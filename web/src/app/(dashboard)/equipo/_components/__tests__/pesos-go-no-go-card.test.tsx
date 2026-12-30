/** Pesos de la matriz go/no-go en Equipo → Organización (CU-06): criterios, etiquetas y umbral salen de la API. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import type { Schemas } from "@/lib/api-types";
import { pursuitKeys } from "@/lib/query-keys";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

import { partesDelTotal, PesosGoNoGoCard } from "../pesos-go-no-go-card";

const { toastSuccess } = vi.hoisted(() => ({ toastSuccess: vi.fn() }));
vi.mock("@/lib/toast", () => ({ toast: { success: toastSuccess, error: vi.fn() } }));

const RUTA = "/api/v1/organizations/go-no-go/weights?organization_id=7";
const criterio = (c: string, etiqueta: string, peso: number): Schemas["GoNoGoCriterioOut"] => ({
  criterio: c,
  etiqueta,
  invertido: c === "riesgo",
  peso,
});

const PESOS: Schemas["GoNoGoWeightsOut"] = {
  organization_id: 7,
  umbral: 3,
  criterios: [
    criterio("encaje", "Encaje estratégico", 2),
    criterio("capacidad", "Capacidad de ejecución", 1),
    criterio("competencia", "Posición frente a la competencia", 1),
    criterio("rentabilidad", "Rentabilidad esperada", 0),
    criterio("riesgo", "Riesgo (5 = riesgo bajo)", 1),
  ],
};

/** Pinta la tarjeta y devuelve las llamadas hechas con cada método. */
function pintar({ canManage = true, api = () => jsonResponse(PESOS), client = crearQueryClientDePrueba() } = {}) {
  const fetchMock = vi.fn(async (..._llamada: unknown[]) => api());
  vi.stubGlobal("fetch", fetchMock);
  render(<PesosGoNoGoCard organizationId={7} canManage={canManage} />, { wrapper: conProveedores(client) });
  return (metodo: string) => fetchMock.mock.calls.filter((llamada) => callMethod(llamada) === metodo);
}

const escribir = (etiqueta: string, value: string) =>
  fireEvent.change(screen.getByLabelText(etiqueta), { target: { value } });
const guardar = () => fireEvent.click(screen.getByRole("button", { name: "Guardar pesos" }));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("PesosGoNoGoCard", () => {
  it("pinta cada peso con su parte del total, que se recalcula al escribir, y el umbral", async () => {
    const llamadas = pintar();

    expect(await screen.findByLabelText("Encaje estratégico")).toHaveValue("2");
    expect(screen.getByLabelText("Riesgo (5 = riesgo bajo)")).toHaveValue("1");
    // 2 de un total de 5.
    expect(screen.getByText("40% del total")).toBeInTheDocument();
    expect(screen.getByText("0% del total")).toBeInTheDocument();
    expect(screen.getByText(/media ponderada de 3,0 o más/)).toBeInTheDocument();
    expect(callUrl(llamadas("GET")[0])).toBe(RUTA);

    // 6 de un total de 9.
    escribir("Encaje estratégico", "6");
    expect(await screen.findByText("67% del total")).toBeInTheDocument();
  });

  it("guarda todos los pesos como número e invalida la matriz de todas las fichas, no la lista", async () => {
    const client = crearQueryClientDePrueba();
    const claves = [pursuitKeys.goNoGo(9), pursuitKeys.goNoGo(12)].map((clave) => [...clave, 7]);
    const claveLista = pursuitKeys.list({ estado: "abierto" });
    for (const clave of [...claves, claveLista]) client.setQueryData(clave, {});
    const llamadas = pintar({ client });
    await screen.findByLabelText("Rentabilidad esperada");
    escribir("Rentabilidad esperada", "1,5");
    guardar();

    await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
    const [put] = llamadas("PUT");
    expect(callUrl(put)).toBe(RUTA);
    expect(JSON.parse(String((put[1] as RequestInit).body))).toEqual({
      pesos: { encaje: 2, capacidad: 1, competencia: 1, rentabilidad: 1.5, riesgo: 1 },
    });
    // El total de cada ficha lo calcula el servidor con estos pesos.
    expect(claves.map((clave) => client.getQueryState(clave)?.isInvalidated)).toEqual([true, true]);
    expect(client.getQueryState(claveLista)?.isInvalidated).toBe(false);
  });

  it("un peso fuera de rango se explica bajo su campo y no llama a la API", async () => {
    const llamadas = pintar();
    const campo = await screen.findByLabelText("Capacidad de ejecución");
    escribir("Capacidad de ejecución", "-1");
    guardar();

    expect(await screen.findByText("Escribe un peso entre 0 y 100.")).toBeInTheDocument();
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(llamadas("PUT")).toHaveLength(0);
  });

  it("todos a cero no se guarda: el backend volvería en silencio a los pesos iguales", async () => {
    const llamadas = pintar();
    await screen.findByLabelText("Encaje estratégico");
    for (const { etiqueta } of PESOS.criterios) escribir(etiqueta, "0");
    guardar();

    expect(await screen.findByRole("alert")).toHaveTextContent(/Al menos un criterio tiene que pesar algo/);
    expect(llamadas("PUT")).toHaveLength(0);
  });

  it("sin permiso se lee pero no se ofrece guardar", async () => {
    pintar({ canManage: false });
    expect(await screen.findByLabelText("Encaje estratégico")).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Guardar/ })).not.toBeInTheDocument();
    expect(screen.getByText("Solo un propietario o un administrador puede cambiarlos.")).toBeInTheDocument();
  });

  it("si la API falla, lo dice y ofrece reintentar", async () => {
    pintar({ api: () => jsonResponse({ detail: "No sos miembro de esa organización." }, 403) });
    const aviso = await screen.findByRole("alert");
    expect(within(aviso).getByText("No se pudieron cargar los pesos del go/no-go")).toBeInTheDocument();
    expect(within(aviso).getByRole("button", { name: /Reintentar/ })).toBeInTheDocument();
  });
});

it("partesDelTotal reparte sobre lo que es un número válido y calla lo demás", () => {
  expect(partesDelTotal({ a: "1", b: "3", c: "", d: "x" })).toEqual({ a: 25, b: 75, c: null, d: null });
  expect(partesDelTotal({ a: "0", b: "0" })).toEqual({ a: null, b: null });
});
