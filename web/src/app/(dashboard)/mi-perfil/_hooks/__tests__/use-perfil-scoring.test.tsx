import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { Schemas } from "@/lib/api-types";
import { conProveedores } from "@/test/proveedores";
import { apiDoble } from "@/test/respuesta-api";

const { toast } = vi.hoisted(() => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/toast", () => ({ toast }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn(), primeraVez: () => true }));

const organizacion: { actual: number | null | undefined } = { actual: 5 };
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => organizacion.actual,
  organizacionResuelta: (id: unknown) => id !== undefined,
}));

import { hydrateWeights } from "../../_lib/pesos";
import { cuerpoDePerfil, PERFIL_VACIO, usePerfilScoring } from "../use-perfil-scoring";

const RUTA = "/api/v1/me/profile";
const PERFIL: Schemas["UserProfileOut"] = {
  weights: { importe: 30, plazo: 10, competencia: 20, margen: 20, afinidad: 10, senal_tecnica: 10 },
  afinidad_keywords: ["sap"],
  excluidas: ["licencias"],
  cpvs: ["72000000"],
  ccaa: ["Galicia"],
  importe_min: 50000,
  importe_max: null,
  inherited: false,
  organization_id: 5,
  visibility: "organization",
  updated_at: "2026-09-06T16:57:21+00:00",
};
let api: ReturnType<typeof apiDoble>;

/** El GET y el PUT contestan con el perfil, como la API. */
function montar(perfil: object = PERFIL) {
  api = apiDoble({ [`GET ${RUTA}`]: [200, perfil], [`PUT ${RUTA}`]: [200, perfil] });
  return renderHook(() => usePerfilScoring(), { wrapper: conProveedores() });
}
async function montarCargado() {
  const vista = montar();
  await waitFor(() => expect(vista.result.current.valores.afinidad_keywords).toEqual(["sap"]));
  return vista;
}
const guardados = () => api.llamadas(`PUT ${RUTA}`).map(({ cuerpo }) => cuerpo);

beforeEach(() => {
  organizacion.actual = 5;
});

describe("cuerpoDePerfil", () => {
  it("una lista vacía viaja como null: sin preferencia", () => {
    expect(cuerpoDePerfil(PERFIL_VACIO, 5)).toEqual({
      weights: null,
      afinidad_keywords: null,
      excluidas: null,
      cpvs: null,
      ccaa: null,
      importe_min: null,
      importe_max: null,
      organization_id: 5,
      visibility: "private",
    });
  });

  const propios = { importe: 30, plazo: 5, competencia: 20, margen: 20, afinidad: 15, senal_tecnica: 10 };
  const globales = hydrateWeights(null);
  // Apagar la penalización sí es una elección propia, aunque el 100 no cambie.
  const sinPenalizar = { ...globales, organo_anula_frecuente: 0 };
  it.each([
    ["si suman 100, viajan", propios, propios],
    ["si no suman 100, no", { ...propios, importe: 21 }, null],
    ["los globales no se guardan como propios: el perfil sigue a los que haya", globales, null],
    ["los globales sin la penalización, sí", sinPenalizar, sinPenalizar],
  ])("pesos: %s", (_caso, weights, enviados) => {
    expect(cuerpoDePerfil({ ...PERFIL_VACIO, weights }, null).weights).toEqual(enviados);
  });
});

describe("usePerfilScoring", () => {
  it("carga el perfil de la organización activa y rellena el formulario sin marcarlo sucio", async () => {
    const { result } = await montarCargado();
    expect(api.llamadas(`GET ${RUTA}`)[0].url).toBe(`${RUTA}?organization_id=5`);
    expect(result.current).toMatchObject({ hasProfile: true, dirty: false, motivoBloqueo: null });
    expect(result.current.valores).toMatchObject({
      excluidas: ["licencias"],
      ccaa: ["Galicia"],
      importe_min: 50000,
      importe_max: null,
      visibility: "organization",
    });
  });

  it("no pide el perfil mientras no se sabe la organización", () => {
    organizacion.actual = undefined;
    const { result } = montar();
    expect(api.llamadas(`GET ${RUTA}`)).toHaveLength(0);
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

  it("una palabra no puede estar en lo que haces y en lo que no quieres ver", async () => {
    const { result } = await montarCargado();

    act(() => result.current.anadirIntereses({ palabras: ["Licencias", "abap"], cpvs: ["72000000", "48000000"] }));
    expect(result.current.valores).toMatchObject({
      afinidad_keywords: ["sap", "Licencias", "abap"],
      excluidas: [],
      cpvs: ["72000000", "48000000"],
    });
    expect(result.current.dirty).toBe(true);

    act(() => result.current.excluir(["SAP"]));
    expect(result.current.valores).toMatchObject({ afinidad_keywords: ["Licencias", "abap"], excluidas: ["SAP"] });

    act(() => result.current.volverAVer("SAP"));
    expect(result.current.valores.excluidas).toEqual([]);
  });

  it("alternar una comunidad la añade o la quita", async () => {
    const { result } = await montarCargado();
    act(() => result.current.alternarCcaa("Asturias"));
    expect(result.current.valores.ccaa).toEqual(["Galicia", "Asturias"]);
    act(() => result.current.alternarCcaa("Galicia"));
    expect(result.current.valores.ccaa).toEqual(["Asturias"]);
  });

  it("guardar manda el formulario entero, y «Deshacer» vuelve a lo que había", async () => {
    const { result } = await montarCargado();

    act(() => result.current.quitarPalabra("sap"));
    act(() => result.current.guardar());
    await waitFor(() => expect(guardados()).toHaveLength(1));
    expect(guardados()[0]).toMatchObject({
      afinidad_keywords: null,
      excluidas: ["licencias"],
      cpvs: ["72000000"],
      ccaa: ["Galicia"],
      organization_id: 5,
    });

    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    const [, { action }] = toast.success.mock.calls[0];
    act(() => action.onClick());
    await waitFor(() => expect(guardados()).toHaveLength(2));
    expect(guardados()[1]).toMatchObject({ afinidad_keywords: ["sap"] });
  });

  it("guardar la primera vez no ofrece deshacer: no había nada", async () => {
    const { result } = montar({ inherited: false, visibility: "private" });
    await waitFor(() => expect(result.current.data).toBeDefined());
    act(() => result.current.guardarCon({ afinidad_keywords: ["sap"], importe_max: 5e6 }));
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    expect(guardados()[0]).toMatchObject({ afinidad_keywords: ["sap"], importe_max: 5e6, weights: null });
    expect(toast.success.mock.calls[0][1]).toBeUndefined();
  });
});
