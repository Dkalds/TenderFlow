/** La tira de salud de Ops: cuatro preguntas de guardia, cada una con su puerta. */
import { describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { OpsHealthStrip } from "../_components/health-strip";
import { colgada, fallo, montarOps, pedidas } from "./montar-ops";

const FUENTES = {
  sources: [],
  healthy_sources: 7,
  total_sources: 7,
  healthy_sources_pct: 100,
  generated_at: "2026-10-09T02:00:00+00:00",
};

const EJECUCIONES = {
  ventana_dias: 7,
  horizonte_dias: 90,
  pasos_en_error: 2,
  generado_at: "2026-10-09T02:00:00+00:00",
  pasos: Array.from({ length: 22 }, (_, i) => ({
    paso: `paso_${i}`,
    tier: "bloqueante",
    ultimo_estado: i < 2 ? "error" : "ok",
    fallos: 0,
    ejecuciones: 1,
  })),
  trabajos: [],
};

const montar = ({
  admin = true as Parameters<typeof montarOps>[2],
  fuentes = FUENTES as object,
  calidad = { dlq_count: 6, last_scrape_hours_ago: 30 } as object,
  ejecuciones = EJECUCIONES as object,
} = {}) =>
  montarOps(
    <OpsHealthStrip />,
    (url) => {
      if (url.startsWith("/api/v1/analytics/source-freshness")) return fuentes;
      if (url.startsWith("/api/v1/analytics/quality")) return calidad;
      return url.startsWith("/api/v1/admin/ejecuciones") ? ejecuciones : {};
    },
    admin,
  );

/** La celda entera (es un enlace) a partir de su rótulo. */
const celda = async (rotulo: string) => (await screen.findByText(rotulo)).closest("a")!;
const pideEjecuciones = (fetchMock: ReturnType<typeof montar>) =>
  pedidas(fetchMock).some((url) => url.includes("/admin/ejecuciones"));

describe("OpsHealthStrip", () => {
  it("cada celda lleva a la vista donde se actúa, y ninguna cuenta un acumulado", async () => {
    montar();

    expect(await celda("Fuentes al día")).toHaveAttribute("href", "/ops?vista=calidad");
    expect(await celda("Última ingesta")).toHaveAttribute("href", "/ops?vista=calidad");
    expect(await celda("Cola de errores")).toHaveAttribute("href", "/ops?vista=ejecuciones");
    expect(await celda("Pasos del cierre")).toHaveAttribute("href", "/ops?vista=ejecuciones");
    expect(screen.queryByText("Etiquetas registradas")).not.toBeInTheDocument();
  });

  it("sin ninguna fuente registrada no dice «0 de 0»", async () => {
    montar({ fuentes: { ...FUENTES, healthy_sources: 0, total_sources: 0, healthy_sources_pct: null } });

    const fuentes = within(await celda("Fuentes al día"));
    expect(await fuentes.findByText("ninguna fuente registrada")).toBeInTheDocument();
    expect(fuentes.queryByText(/0/)).not.toBeInTheDocument();
  });

  it("dice cuántos pasos del cierre están rotos y que la ingesta va atrasada", async () => {
    montar();

    const pasos = within(await celda("Pasos del cierre"));
    expect(await pasos.findByText("2 con error")).toBeInTheDocument();
    expect(pasos.getByText("de 22, en su última ejecución")).toBeInTheDocument();
    expect(await within(await celda("Última ingesta")).findByText("Desfasada")).toBeInTheDocument();
  });

  it("si ningún paso ha corrido no dice «sin fallos»", async () => {
    const pasos = EJECUCIONES.pasos.map((paso) => ({ ...paso, ultimo_estado: "sin_ejecuciones", ejecuciones: 0 }));
    montar({ ejecuciones: { ...EJECUCIONES, pasos_en_error: 0, pasos } });

    const cierre = within(await celda("Pasos del cierre"));
    expect(await cierre.findByText("ninguna ejecución registrada")).toBeInTheDocument();
    expect(cierre.queryByText("Sin fallos")).not.toBeInTheDocument();
  });

  it("sin recuento de la cola enseña una raya, no un cero", async () => {
    montar({ calidad: fallo() });

    const cola = within(await celda("Cola de errores"));
    expect(await cola.findByText("sin dato")).toBeInTheDocument();
    expect(cola.queryByText("0")).not.toBeInTheDocument();
  });

  it("sin permisos de administrador no pide ni pinta los pasos del cierre", async () => {
    const fetchMock = montar({ admin: false });

    await celda("Cola de errores");
    await waitFor(() => expect(screen.queryByText("Pasos del cierre")).not.toBeInTheDocument());
    expect(pideEjecuciones(fetchMock)).toBe(false);
  });

  it("mientras llega el dato no dice «sin dato»: todavía no se sabe", async () => {
    montar({ calidad: colgada() });

    expect(within(await celda("Cola de errores")).queryByText("sin dato")).not.toBeInTheDocument();
    expect(within(await celda("Última ingesta")).queryByText("sin dato")).not.toBeInTheDocument();
  });

  it("mientras se resuelve la sesión reserva la celda de los pasos sin pedir nada", async () => {
    // La tira no debe pasar de tres columnas a cuatro al llegar la sesión.
    const fetchMock = montar({ admin: "sesión en vuelo" });

    await celda("Pasos del cierre");
    expect(pideEjecuciones(fetchMock)).toBe(false);
  });
});
