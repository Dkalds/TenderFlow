/** Pinta el reparto por fase que publica `/pursuits/metrics`, sin contar oportunidades en el navegador. */
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { PursuitMetrics } from "@/lib/api-types";
import { trimestreDe } from "@/lib/utils";
import { filasDeFase, TusOportunidades } from "../tus-oportunidades";

let metricas: Partial<PursuitMetrics>;
vi.mock("@/hooks/use-pursuits", () => ({
  usePursuitMetrics: () => ({ data: metricas, isPending: false, error: null, refetch: vi.fn() }),
}));

type FilaEstado = NonNullable<PursuitMetrics["oportunidades_por_estado"]>[number];
const fila = (estado: FilaEstado["estado"], n: number, proximo_cierre: string | null = null): FilaEstado => ({
  estado,
  n,
  proximo_cierre,
  importe_eur: 0,
  sin_importe: 0,
  sin_decidir: 0,
});
const POR_ESTADO = [
  fila("identified", 1, "2026-12-18"),
  fila("qualifying", 3, "2026-11-30"),
  fila("go_no_go", 0),
  fila("preparing", 0),
  fila("submitted", 0),
  fila("won", 1),
  fila("lost", 1),
  fila("withdrawn", 15),
];

it("filasDeFase da las seis fases, suma las cerradas con su reparto y dice cuándo cierra la primera", () => {
  const filas = filasDeFase(POR_ESTADO, new Date(2026, 10, 16, 10, 0));
  expect(filas.map(({ titulo, n, detalle }) => [titulo, n, detalle])).toEqual([
    ["Identificada", 1, "cierra en 32 d"],
    ["En cualificación", 3, "próximo cierre en 14 d"],
    ["Decisión", 0, null],
    ["Preparando oferta", 0, null],
    ["Presentada", 0, null],
    ["Cerradas", 17, "1 ganada · 1 perdida · 15 retiradas"],
  ]);
});

describe("TusOportunidades", () => {
  const listaDeFases = () => screen.queryByRole("list", { name: "Oportunidades por fase" });

  beforeEach(() => {
    metricas = {
      pipeline_value_eur: 3_300_000,
      awarded_amount_eur: 1_300_000,
      prevision_trimestral: { [trimestreDe(new Date())]: 2_700_000, "2099-Q1": 9_000_000 },
      oportunidades_por_estado: POR_ESTADO,
    };
  });

  it("pinta las fases con su recuento y la previsión del trimestre en curso, no la última del mapa", () => {
    render(<TusOportunidades />);
    const fases = within(listaDeFases()!).getAllByRole("listitem");
    expect(fases).toHaveLength(6);
    expect(fases[5]).toHaveTextContent("Cerradas");
    expect(fases[5]).toHaveTextContent("17");
    expect(screen.getByRole("link", { name: "Abrir Oportunidades" })).toHaveAttribute("href", "/oportunidades");
    const prevision = screen.getByText("Previsión trimestre").closest('[data-slot="stat-cell"]');
    expect(prevision).toHaveTextContent("2,7 M");
    expect(prevision).not.toHaveTextContent("9 M");
  });

  it("con una API sin el reparto no pinta fases a cero: no se sabe, no es que no haya", () => {
    metricas.oportunidades_por_estado = undefined;
    render(<TusOportunidades />);
    expect(listaDeFases()).toBeNull();
    expect(screen.getByText("Valor del pipeline")).toBeInTheDocument();
  });

  it("sin ninguna oportunidad es una línea, no seis fases a cero", () => {
    metricas.oportunidades_por_estado = POR_ESTADO.map(({ estado }) => fila(estado, 0));
    render(<TusOportunidades />);
    expect(screen.getByText(/aún no ha abierto ninguna/)).toBeInTheDocument();
    expect(listaDeFases()).toBeNull();
    expect(screen.queryByText("Valor del pipeline")).toBeNull();
    expect(screen.getByRole("link", { name: "Abrir Oportunidades" })).toHaveAttribute("href", "/oportunidades");
  });

  it("sin previsión para este trimestre lo dice en vez de pintar un cero", () => {
    metricas.prevision_trimestral = {};
    render(<TusOportunidades />);
    expect(screen.getByText("nada con fecha este trimestre")).toBeInTheDocument();
  });
});
