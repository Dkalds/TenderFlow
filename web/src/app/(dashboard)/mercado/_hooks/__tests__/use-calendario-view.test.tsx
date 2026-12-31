import { describe, expect, it, vi } from "vitest";
import { act, waitFor } from "@testing-library/react";

/**
 * Calendario de vencimientos (RFC ux-calendario #2-#4): los conteos del
 * heatmap son los del backend, no un reparto de otra serie (ADR-014), y cada
 * día enlaza al listado exacto que cuenta.
 */

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import {
  buildCalendarGrid,
  dayMapFromTrends,
  dayMapFromVencimientos,
  cierreHref,
  dowFromDays,
  monthlyFromDays,
  useCalendarioView,
  type CalendarWeek,
  type VencimientosResponse,
} from "../use-calendario-view";
import { montarConAmbito } from "./montar-con-ambito";

const anio = new Date().getFullYear();

const VENCIMIENTOS: VencimientosResponse = {
  desde: `${anio}-01-01`,
  hasta: `${anio}-12-31`,
  dias: [
    { fecha: `${anio}-03-02`, count: 4, importe: 1000 },
    { fecha: `${anio}-03-09`, count: 1, importe: 50 },
  ],
  total: 5,
  despues: 0,
  dia_pico: { fecha: `${anio}-03-02`, count: 4, importe: 1000 },
  kpis: { en_plazo: 5, hoy: `${anio}-03-01`, vencen_hoy: 0, vencen_7d: 4, vencen_resto_mes: 4 },
};
const TRENDS = { series: [{ period: `${anio}-05-05`, count: 9, importe: 10 }] };

const montar = () =>
  montarConAmbito(useCalendarioView, "?ccaa=Galicia", (ruta) =>
    ruta.includes("/calendario/vencimientos") ? VENCIMIENTOS : TRENDS,
  );
const dia = (weeks: CalendarWeek[], fecha: string) => weeks.flatMap((w) => w.days).find((d) => d?.dateStr === fecha)!;

describe("useCalendarioView", () => {
  it("la vista principal pide los cierres del año con el ámbito y pinta el conteo real de cada día", async () => {
    const { result, urls } = montar();
    expect(result.current.modo).toBe("vencimientos");
    await waitFor(() => expect(result.current.vencimientos).toBeDefined());

    const pedida = urls().find((u) => u.pathname === "/api/v1/analytics/calendario/vencimientos")!;
    expect(Object.fromEntries(pedida.searchParams)).toMatchObject({
      desde: `${anio}-01-01`,
      hasta: `${anio}-12-31`,
      ccaa: "Galicia",
    });
    // La serie de publicaciones no se pide mientras no se mire.
    expect(urls().some((u) => u.pathname === "/api/v1/analytics/trends")).toBe(false);

    const { weeks, monthlyData } = result.current;
    expect(dia(weeks, `${anio}-03-02`).count).toBe(4);
    expect(dia(weeks, `${anio}-03-03`).count).toBe(0);
    expect(monthlyData).toEqual([{ mes: "Mar", count: 5, importe: 1050 }]);
  });

  it("los próximos 7 días salen del año cargado, sin otra petición", async () => {
    const { result, urls } = montar();
    await waitFor(() => expect(result.current.proximos7).toHaveLength(7));
    expect(result.current.proximos7.slice(0, 3)).toEqual([
      { fecha: `${anio}-03-01`, count: 0 },
      { fecha: `${anio}-03-02`, count: 4 },
      { fecha: `${anio}-03-03`, count: 0 },
    ]);
    expect(urls()).toHaveLength(1);
  });

  it("a caballo de dos años pide su rango, y mientras no llega no los da por ceros", async () => {
    let servirRango = false;
    const sietes = { ...VENCIMIENTOS, dias: [{ fecha: `${anio + 1}-01-02`, count: 7, importe: 1 }] };
    const { result, urls, client } = montarConAmbito(useCalendarioView, "?ccaa=Galicia", (ruta) =>
      ruta.includes(`desde=${anio}-12-30`)
        ? servirRango
          ? sietes
          : null
        : { ...VENCIMIENTOS, kpis: { ...VENCIMIENTOS.kpis, hoy: `${anio}-12-30` } },
    );
    await waitFor(() => expect(urls()).toHaveLength(2));
    expect(Object.fromEntries(urls()[1].searchParams)).toMatchObject({
      desde: `${anio}-12-30`,
      hasta: `${anio + 1}-01-05`,
      ccaa: "Galicia",
    });
    expect(result.current.proximos7).toEqual([]);

    servirRango = true;
    await act(() => client.invalidateQueries());
    await waitFor(() => expect(result.current.proximos7).toHaveLength(7));
    expect(result.current.proximos7[3]).toEqual({ fecha: `${anio + 1}-01-02`, count: 7 });
  });

  it("al cambiar de año sigue cargando hasta que llega el suyo: no pinta el anterior como ceros", async () => {
    let servirSiguiente = false;
    const siguiente = { ...VENCIMIENTOS, desde: `${anio + 1}-01-01`, hasta: `${anio + 1}-12-31` };
    const { result, client } = montarConAmbito(useCalendarioView, "", (ruta) =>
      ruta.includes(`desde=${anio + 1}-01-01`) ? (servirSiguiente ? siguiente : null) : VENCIMIENTOS,
    );
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    act(() => result.current.setSelectedYear(anio + 1));
    expect(result.current.vencimientos).toBeDefined();
    expect(result.current.isLoading).toBe(true);

    servirSiguiente = true;
    await act(() => client.invalidateQueries());
    await waitFor(() => expect(result.current.isLoading).toBe(false));
  });

  it("el conmutador cambia a publicaciones y pide la serie diaria", async () => {
    const { result, urls } = montar();
    act(() => result.current.setModo("publicaciones"));
    const trends = await waitFor(() => {
      const pedida = urls().find((u) => u.pathname === "/api/v1/analytics/trends");
      expect(pedida).toBeDefined();
      return pedida!;
    });
    expect(trends.searchParams.get("group_by")).toBe("day");
  });
});

describe("derivaciones del calendario", () => {
  it("marca hoy y los seis días siguientes, no el séptimo", () => {
    const { weeks } = buildCalendarGrid(dayMapFromVencimientos(VENCIMIENTOS), 2026, new Date(2026, 2, 1));
    expect(dia(weeks, "2026-03-01")).toMatchObject({ esHoy: true, proximos7: true });
    expect(dia(weeks, "2026-03-07").proximos7).toBe(true);
    expect(dia(weeks, "2026-03-08").proximos7).toBe(false);
    expect(dia(weeks, "2026-02-28").proximos7).toBe(false);
  });

  it("la rejilla empieza en lunes y deja fuera los días de otro año", () => {
    const { weeks, months } = buildCalendarGrid(new Map(), 2026, new Date(2026, 5, 1));
    // 1-ene-2026 es jueves: lunes-miércoles de esa semana son de 2025.
    expect(weeks[0].days.slice(0, 3)).toEqual([null, null, null]);
    expect(weeks[0].days[3]!.dateStr).toBe("2026-01-01");
    expect(months[0].label).toBe("Ene");
  });

  it("cada día enlaza al histórico, que tiene todo lo que cuenta: también lo anulado antes de cerrar", () => {
    expect(cierreHref("2099-03-02")).toBe("/detalle?cierre_desde=2099-03-02&cierre_hasta=2099-03-02&historico=1");
  });

  it("la serie de publicaciones descarta periodos que no son días", () => {
    const m = dayMapFromTrends([
      { period: "2026-01-05", count: 2, importe: 5 },
      { period: "2026-W02", count: 99, importe: 0 },
    ]);
    expect(Array.from(m.keys())).toEqual(["2026-01-05"]);
    expect(monthlyFromDays(m, 2026)).toEqual([{ mes: "Ene", count: 2, importe: 5 }]);
    // 5-ene-2026 es lunes.
    expect(dowFromDays(m, 2026)[0]).toEqual({ dia: "Lun", promedio: 2 });
  });
});
