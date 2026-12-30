/**
 * Matriz go/no-go de la ficha (C6.4, CU-06): el total, el umbral y la
 * recomendación son los del servidor, y puntuar manda un PUT por criterio.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import type { PuntuacionGoNoGo } from "@/hooks/use-pursuit-go-no-go";
import { conProveedores } from "@/test/proveedores";

const h = vi.hoisted(() => ({ puedeEscribir: true, toastSuccess: vi.fn() }));

vi.mock("@/lib/toast", () => ({ toast: { success: h.toastSuccess, error: vi.fn() } }));
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 7,
  organizacionResuelta: (id: unknown) => id !== undefined,
  usePuedeEscribir: () => h.puedeEscribir,
}));

import { MatrizGoNoGo } from "../_components/matriz-go-no-go";
import { oportunidad } from "../../__tests__/oportunidad";

const RUTA = "/api/v1/pursuits/9/go-no-go?organization_id=7";

type Puntuaciones = Partial<Record<string, [number, string | null]>>;
const PARCIAL: Puntuaciones = {
  encaje: [4, "Encaja con la práctica de ERP"],
  capacidad: [2, null],
  competencia: [3, null],
};

function criterios(puntuaciones: Puntuaciones): PuntuacionGoNoGo["criterios"] {
  return [
    { criterio: "encaje", etiqueta: "Encaje estratégico", invertido: false },
    { criterio: "capacidad", etiqueta: "Capacidad de ejecución", invertido: false },
    { criterio: "competencia", etiqueta: "Posición frente a la competencia", invertido: false },
    { criterio: "rentabilidad", etiqueta: "Rentabilidad esperada", invertido: false },
    { criterio: "riesgo", etiqueta: "Riesgo (5 = riesgo bajo)", invertido: true },
  ].map((base) => {
    const [puntuacion = null, motivo = null] = puntuaciones[base.criterio] ?? [];
    return { ...base, puntuacion, motivo, author_name: puntuacion === null ? null : "Ana Soria" };
  });
}

function matriz(extra: Partial<PuntuacionGoNoGo> = {}): PuntuacionGoNoGo {
  return {
    pursuit_id: 9,
    organization_id: 7,
    criterios: criterios(PARCIAL),
    total: 3,
    umbral: 3,
    recomendacion: "go",
    criterios_puntuados: 3,
    completa: false,
    decision: "pending",
    discrepa: false,
    ...extra,
  };
}

/** Pinta la matriz con esa respuesta (y con `tras` después del PUT) y espera a que llegue. */
async function pintar(respuesta = matriz(), tras = respuesta) {
  const fetchMock = vi.fn(async (...llamada: [RequestInfo | URL, RequestInit?]) =>
    callUrl(llamada) === RUTA
      ? jsonResponse(callMethod(llamada) === "PUT" ? tras : respuesta)
      : jsonResponse({ detail: "no esperada" }, 404),
  );
  vi.stubGlobal("fetch", fetchMock);
  render(<MatrizGoNoGo pursuit={oportunidad()} />, { wrapper: conProveedores() });
  return { fetchMock, total: await screen.findByLabelText("Puntuación total") };
}

beforeEach(() => {
  h.puedeEscribir = true;
});
afterEach(() => vi.unstubAllGlobals());

describe("MatrizGoNoGo", () => {
  it("enseña el total, el umbral y la recomendación del servidor, sobre cuántos criterios", async () => {
    const { fetchMock, total } = await pintar(matriz({ total: 3.33 }));

    expect(total).toHaveTextContent("3,33");
    expect(screen.getByText("Recomienda GO")).toBeInTheDocument();
    expect(screen.getByText("Umbral para el GO: 3,0")).toBeInTheDocument();
    expect(screen.getByText("3 de 5 puntuados")).toBeInTheDocument();
    expect(screen.getByText(/Provisional: calculada solo sobre 3 de 5 criterios/)).toBeInTheDocument();
    // Los criterios y sus etiquetas salen de la respuesta.
    expect(screen.getByText("Riesgo (5 = riesgo bajo)")).toBeInTheDocument();
    expect(callUrl(fetchMock.mock.calls[0])).toBe(RUTA);
    // Donde se cambian los pesos: Equipo → Organización.
    expect(screen.getByRole("link", { name: "Pesos de los criterios" })).toHaveAttribute(
      "href",
      "/equipo?tab=organizacion",
    );
  });

  it("completa y con la decisión que recomienda, ni es provisional ni avisa de contradicción", async () => {
    await pintar(
      matriz({
        criterios: criterios({
          encaje: [4, null],
          capacidad: [4, null],
          competencia: [3, null],
          rentabilidad: [4, null],
          riesgo: [5, null],
        }),
        total: 4,
        criterios_puntuados: 5,
        completa: true,
        decision: "go",
      }),
    );

    expect(screen.getByText("Calculada sobre los 5 criterios.")).toBeInTheDocument();
    expect(screen.queryByText(/Provisional/)).not.toBeInTheDocument();
    expect(screen.queryByText(/contradice la matriz/)).not.toBeInTheDocument();
  });

  it("sin ningún criterio puntuado no enseña un total inventado", async () => {
    const { total } = await pintar(
      matriz({ criterios: criterios({}), total: 0, recomendacion: "sin_datos", criterios_puntuados: 0 }),
    );

    expect(total).toHaveTextContent("—");
    expect(screen.getByText("Sin criterios puntuados")).toBeInTheDocument();
    expect(screen.getByText("Puntúa al menos un criterio para obtener una recomendación.")).toBeInTheDocument();
  });

  it("avisa cuando la decisión tomada discrepa de la recomendación", async () => {
    await pintar(matriz({ total: 2.2, recomendacion: "no_go", decision: "go", discrepa: true }));

    expect(screen.getByText("La decisión GO contradice la matriz")).toBeInTheDocument();
    expect(screen.getByText(/La matriz recomienda NO-GO/)).toBeInTheDocument();
  });

  it("puntuar un criterio con su motivo manda el PUT y pasa a la matriz recalculada", async () => {
    const { fetchMock } = await pintar(
      matriz(),
      matriz({
        criterios: criterios({ ...PARCIAL, rentabilidad: [5, "Margen alto"] }),
        total: 3.5,
        criterios_puntuados: 4,
      }),
    );
    // Sin cambios no se ofrece guardar.
    expect(screen.queryByRole("button", { name: /^Guardar/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/contradice la matriz/)).not.toBeInTheDocument();

    const grupo = screen.getByRole("group", { name: "Puntuación de «Rentabilidad esperada»" });
    fireEvent.click(within(grupo).getByRole("button", { name: "5" }));
    fireEvent.change(screen.getByLabelText("Motivo de «Rentabilidad esperada»"), { target: { value: "Margen alto" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar «Rentabilidad esperada»" }));

    await waitFor(() => expect(screen.getByLabelText("Puntuación total")).toHaveTextContent("3,50"));
    const put = fetchMock.mock.calls.find((llamada) => callMethod(llamada) === "PUT")!;
    expect(callUrl(put)).toBe(RUTA);
    expect(JSON.parse(String(put[1]?.body))).toEqual({
      criterio: "rentabilidad",
      puntuacion: 5,
      motivo: "Margen alto",
    });
    expect(screen.getByText("4 de 5 puntuados")).toBeInTheDocument();
    expect(h.toastSuccess).toHaveBeenCalledWith("Puntuación guardada");
    // Ya no hay nada sin guardar.
    expect(screen.queryByRole("button", { name: /^Guardar/ })).not.toBeInTheDocument();
  });

  it("no deja guardar un motivo sin puntuación", async () => {
    await pintar();
    fireEvent.change(screen.getByLabelText("Motivo de «Riesgo (5 = riesgo bajo)»"), {
      target: { value: "Plazo muy justo" },
    });
    expect(screen.getByRole("button", { name: "Guardar «Riesgo (5 = riesgo bajo)»" })).toBeDisabled();
  });

  it("quien no puede escribir lee las puntuaciones sin controles", async () => {
    h.puedeEscribir = false;
    await pintar();

    expect(screen.getByText("4 de 5")).toBeInTheDocument();
    expect(screen.getByText("Encaja con la práctica de ERP")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: /Puntuación de/ })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/^Motivo de/)).not.toBeInTheDocument();
  });
});
