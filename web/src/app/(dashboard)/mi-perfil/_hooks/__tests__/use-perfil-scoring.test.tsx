import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import { callMethod, callUrl } from "@/hooks/__tests__/fetch-call";
import type { Schemas } from "@/lib/api-types";
import { conProveedores } from "@/test/proveedores";
import { apiResponde, cuerpoEnviado } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn(), primeraVez: () => true }));

const organizacion: { actual: number | null | undefined } = { actual: 5 };
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => organizacion.actual,
  organizacionResuelta: (id: unknown) => id !== undefined,
}));

import { hydrateWeights } from "../../_lib/pesos";
import { cuerpoDePerfil, usePerfilScoring, type PerfilValores } from "../use-perfil-scoring";

const PERFIL: Schemas["UserProfileOut"] = {
  weights: { importe: 30, plazo: 10, competencia: 20, margen: 20, afinidad: 10, senal_tecnica: 10 },
  afinidad_keywords: ["sap"],
  cpvs: ["72000000"],
  importe_min: 50000,
  importe_max: null,
  inherited: false,
  organization_id: 5,
  visibility: "organization",
  updated_at: "2026-09-06T16:57:21+00:00",
};

/** El GET y el PUT contestan con el perfil, como la API. */
function montar(perfil = PERFIL) {
  const fetchMock = apiResponde(200, perfil);
  return { ...renderHook(() => usePerfilScoring(), { wrapper: conProveedores() }), fetchMock };
}
async function montarCargado(perfil = PERFIL) {
  const vista = montar(perfil);
  await waitFor(() => expect(vista.result.current.keywords).toEqual(["sap"]));
  return vista;
}

beforeEach(() => {
  organizacion.actual = 5;
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("cuerpoDePerfil", () => {
  const base: PerfilValores = {
    weights: { importe: 30, plazo: 5, competencia: 20, margen: 20, afinidad: 15, senal_tecnica: 10 },
    afinidad_keywords: [],
    cpvs: [],
    importe_min: "",
    importe_max: "",
    visibility: "private",
  };

  it("una lista vacía viaja como null y los importes vacíos también", () => {
    expect(cuerpoDePerfil(base, 5)).toMatchObject({
      afinidad_keywords: null,
      cpvs: null,
      importe_min: null,
      importe_max: null,
      organization_id: 5,
    });
  });

  const globales = hydrateWeights(null);
  // Apagar la penalización sí es una elección propia, aunque el 100 no cambie.
  const sinPenalizar = { ...globales, organo_anula_frecuente: 0 };
  it.each([
    ["si suman 100, viajan", base.weights, base.weights],
    ["si no suman 100, no", { ...base.weights, importe: 21 }, null],
    ["los globales no se guardan como propios: el perfil sigue a los que haya", globales, null],
    ["los globales sin la penalización, sí", sinPenalizar, sinPenalizar],
  ])("pesos: %s", (_caso, weights, enviados) => {
    expect(cuerpoDePerfil({ ...base, weights }, null).weights).toEqual(enviados);
  });
});

describe("usePerfilScoring", () => {
  it("carga el perfil de la organización activa y rellena el formulario sin marcarlo sucio", async () => {
    const { result, fetchMock } = await montarCargado();

    expect(callUrl(fetchMock.mock.calls[0])).toBe("/api/v1/me/profile?organization_id=5");
    expect(result.current).toMatchObject({
      importeMin: "50000",
      hasProfile: true,
      sharedWithOrganization: true,
      dirty: false,
    });
  });

  it("no pide el perfil mientras no se sabe la organización", () => {
    organizacion.actual = undefined;
    const { result, fetchMock } = montar();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current.isLoading).toBe(true);
  });

  it("un perfil guardado con todo a null existe; uno que no está guardado, no", async () => {
    const vacio = { inherited: false, visibility: "private" } as const;
    const guardado = montar({ ...vacio, updated_at: PERFIL.updated_at });
    await waitFor(() => expect(guardado.result.current.hasProfile).toBe(true));

    const sinGuardar = montar(vacio);
    await waitFor(() => expect(sinGuardar.result.current.data).toBeDefined());
    expect(sinGuardar.result.current.hasProfile).toBe(false);
  });

  it("pegar varias palabras clave añade cada una, en minúsculas y sin repetir", async () => {
    const { result } = await montarCargado();

    act(() => result.current.setKwInput("SAP, S/4HANA; abap\nabap"));
    act(() => result.current.addKeyword());

    expect(result.current).toMatchObject({ keywords: ["sap", "s/4hana", "abap"], kwInput: "", dirty: true });
  });

  it("un CPV que no es un código o que ya está no se añade", async () => {
    const { result } = await montarCargado();

    act(() => result.current.addCpv("software"));
    act(() => result.current.addCpv("72000000"));
    expect(result.current.cpvs).toEqual(["72000000"]);

    act(() => result.current.addCpv("48000000"));
    expect(result.current.cpvs).toEqual(["72000000", "48000000"]);
  });

  it("guardar manda el PUT con el cuerpo del formulario", async () => {
    const { result, fetchMock } = await montarCargado();

    act(() => result.current.removeKeyword("sap"));
    act(() => result.current.guardar());

    const put = () => fetchMock.mock.calls.findIndex((c) => callMethod(c) === "PUT");
    await waitFor(() => expect(put()).toBeGreaterThan(-1));
    expect(cuerpoEnviado(fetchMock, put())).toMatchObject({
      afinidad_keywords: null,
      cpvs: ["72000000"],
      organization_id: 5,
    });
  });
});
