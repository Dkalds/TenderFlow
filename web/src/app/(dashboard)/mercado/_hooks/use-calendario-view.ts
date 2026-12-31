"use client";

/**
 * Datos y rejilla de la vista Calendario.
 *
 * Dos métricas, las dos diarias y REALES del backend:
 *
 * - **Vencimientos** (vista principal, RFC ux-calendario #2-#4): cierres de
 *   plazo de presentación (`fecha_limite`) por día, desde
 *   `/analytics/calendario/vencimientos`. Cada día cuenta exactamente lo que
 *   abre `cierreHref` con el mismo ámbito, así que la celda es un enlace
 *   honesto (ADR-014, patrón 5).
 * - **Publicaciones** (vista secundaria): la serie `group_by=day` de
 *   `/analytics/trends`.
 *
 * Aquí se calcula geometría, no analítica: dónde cae cada día del año elegido,
 * y las sumas por mes y día de la semana de esos mismos conteos diarios.
 */

import { useMemo, useState } from "react";

import { useFilteredQuery } from "@/hooks/use-filtered-query";
import { urlApi } from "@/lib/api-client";
import { hrefHistorico } from "@/lib/enlaces-licitaciones";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import type { Schemas, TrendPoint } from "@/lib/api-types";

export type VencimientosResponse = Schemas["VencimientosResult"];

export type CalendarioModo = "vencimientos" | "publicaciones";

export const DAY_LABELS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"];
const MONTH_NAMES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];

/**
 * Años navegables en la vista de vencimientos: no hay una serie de la que
 * deducirlos sin pedirla entera, y un plazo rara vez cae a más de un año vista.
 */
const VENCIMIENTOS_ANIOS_ATRAS = 5;
const VENCIMIENTOS_ANIOS_ADELANTE = 1;

export interface DayValue {
  count: number;
  importe: number;
}

export interface DayCell {
  count: number;
  dateStr: string;
  esHoy: boolean;
  /** Hoy o uno de los seis días siguientes. */
  proximos7: boolean;
}

export interface CalendarWeek {
  /** Siete posiciones Lun→Dom; `null` en los días que caen fuera del año. */
  days: (DayCell | null)[];
}

/** Etiqueta de mes anclada a la columna donde empieza. */
export interface MonthLabel {
  label: string;
  weekIdx: number;
}

export interface MonthlyPoint {
  mes: string;
  count: number;
  importe: number;
}

export interface DowPoint {
  dia: string;
  promedio: number;
}

/** `YYYY-MM-DD` en hora LOCAL (la rejilla se construye con fechas locales). */
function isoLocal(d: Date): string {
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${mm}-${dd}`;
}

/** A las que cierran esos días. Al histórico: el calendario cuenta también las anuladas, que en plazo no están. */
export const cierreHref = (desde: string, hasta = desde): string =>
  hrefHistorico({ cierre_desde: desde, cierre_hasta: hasta });

/** Conteo e importe por día desde la serie diaria de publicaciones. */
export function dayMapFromTrends(series: TrendPoint[] | undefined): Map<string, DayValue> {
  const map = new Map<string, DayValue>();
  for (const p of series ?? []) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(p.period)) continue;
    const prev = map.get(p.period) ?? { count: 0, importe: 0 };
    map.set(p.period, { count: prev.count + p.count, importe: prev.importe + (p.importe ?? 0) });
  }
  return map;
}

/** Conteo e importe por día desde la serie de vencimientos. */
export function dayMapFromVencimientos(data: VencimientosResponse | undefined): Map<string, DayValue> {
  const map = new Map<string, DayValue>();
  for (const d of data?.dias ?? []) {
    map.set(d.fecha, { count: d.count, importe: d.importe });
  }
  return map;
}

/** Suma `n` días a una fecha `YYYY-MM-DD` (aritmética en UTC, sin horas). */
export function sumarDias(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

export interface DiaProximo {
  fecha: string;
  count: number;
}

/** Hoy y los seis días siguientes. Sin la respuesta que los cubre, vacío: un cero diría que se midió. */
export function sieteDias(hoy: string | undefined, data: VencimientosResponse | undefined): DiaProximo[] {
  if (!hoy || !data) return [];
  const porDia = dayMapFromVencimientos(data);
  return Array.from({ length: 7 }, (_, n) => {
    const fecha = sumarDias(hoy, n);
    return { fecha, count: porDia.get(fecha)?.count ?? 0 };
  });
}

/** Rejilla semanal Lun→Dom del año, con hoy y los próximos 7 días marcados. */
export function buildCalendarGrid(
  days: Map<string, DayValue>,
  year: number,
  today: Date,
): { weeks: CalendarWeek[]; months: MonthLabel[] } {
  const hoy = isoLocal(today);
  const limite7 = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 7);
  const limite7Str = isoLocal(limite7);

  const startDate = new Date(year, 0, 1);
  const endDate = new Date(year, 11, 31);
  const dow = startDate.getDay() || 7;
  startDate.setDate(startDate.getDate() - (dow - 1));

  const weeks: CalendarWeek[] = [];
  const months: MonthLabel[] = [];
  let lastMonth = -1;
  const current = new Date(startDate);

  while (current <= endDate) {
    const week: (DayCell | null)[] = [];
    for (let d = 0; d < 7; d++) {
      const dayDate = new Date(current.getFullYear(), current.getMonth(), current.getDate() + d);
      if (dayDate.getFullYear() !== year) {
        week.push(null);
        continue;
      }
      const key = isoLocal(dayDate);
      week.push({
        count: days.get(key)?.count ?? 0,
        dateStr: key,
        esHoy: key === hoy,
        proximos7: key >= hoy && key < limite7Str,
      });
      if (dayDate.getMonth() !== lastMonth && d === 0) {
        lastMonth = dayDate.getMonth();
        months.push({ label: MONTH_NAMES[dayDate.getMonth()], weekIdx: weeks.length });
      }
    }
    weeks.push({ days: week });
    current.setDate(current.getDate() + 7);
  }
  return { weeks, months };
}

/** Suma por mes (sólo el año elegido). */
export function monthlyFromDays(days: Map<string, DayValue>, year: number): MonthlyPoint[] {
  const agg = new Map<string, DayValue>();
  for (const [key, v] of days) {
    if (!key.startsWith(`${year}-`)) continue;
    const mes = key.slice(0, 7);
    const prev = agg.get(mes) ?? { count: 0, importe: 0 };
    agg.set(mes, { count: prev.count + v.count, importe: prev.importe + v.importe });
  }
  return Array.from(agg.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([mes, v]) => ({
      mes: MONTH_NAMES[parseInt(mes.slice(5, 7), 10) - 1],
      count: v.count,
      importe: v.importe,
    }));
}

/** Media por día de la semana sobre los días CON dato del año elegido. */
export function dowFromDays(days: Map<string, DayValue>, year: number): DowPoint[] {
  const totals = [0, 0, 0, 0, 0, 0, 0];
  const counts = [0, 0, 0, 0, 0, 0, 0];
  for (const [key, v] of days) {
    if (!key.startsWith(`${year}-`)) continue;
    const [y, m, d] = key.split("-").map(Number);
    const dow = (new Date(y, m - 1, d).getDay() + 6) % 7;
    totals[dow] += v.count;
    counts[dow] += 1;
  }
  return DAY_LABELS.map((label, i) => ({
    dia: label,
    // Un decimal: con medias de dos o tres al día, redondear a enteros las igualaba todas.
    promedio: counts[i] > 0 ? Math.round((totals[i] / counts[i]) * 10) / 10 : 0,
  }));
}

export function useCalendarioView() {
  // eslint-disable-next-line react-hooks/purity -- el año en curso
  const currentYear = new Date().getFullYear();
  const [selectedYear, setSelectedYear] = useState(currentYear);
  const [modo, setModo] = useState<CalendarioModo>("vencimientos");

  const vencimientos = useFilteredQuery(
    ["analytics", "calendario-vencimientos", String(selectedYear)],
    "/api/v1/analytics/calendario/vencimientos",
    // El error lo pinta la vista en línea (PanelError): sin toast además.
    { staleTime: 5 * 60 * 1000, enabled: modo === "vencimientos", meta: META_ERROR_EN_LINEA },
    { desde: `${selectedYear}-01-01`, hasta: `${selectedYear}-12-31` },
  );

  const publicaciones = useFilteredQuery(
    ["analytics", "trends", "day"],
    urlApi("/api/v1/analytics/trends", {}, { group_by: "day" }),
    { staleTime: 5 * 60 * 1000, enabled: modo === "publicaciones", meta: META_ERROR_EN_LINEA },
  );

  // «Próximos 7 días» cuenta desde hoy: si alguno cae fuera del año elegido, el rango se pide aparte.
  const hoy = vencimientos.data?.kpis.hoy;
  const ultimoDia = hoy && sumarDias(hoy, 6);
  const fueraDelAnio = [hoy, ultimoDia].some((d) => d && !d.startsWith(`${selectedYear}-`));
  const rangoSieteDias = useFilteredQuery(
    ["analytics", "calendario-vencimientos", "siete-dias", hoy ?? ""],
    "/api/v1/analytics/calendario/vencimientos",
    { staleTime: 5 * 60 * 1000, enabled: modo === "vencimientos" && fueraDelAnio },
    { desde: hoy ?? "", hasta: ultimoDia ?? "" },
  );

  const activa = modo === "vencimientos" ? vencimientos : publicaciones;
  // Mientras llega un año, la consulta sirve el anterior: pintarlo daría por ceros días que no cubre.
  const deOtroAnio =
    modo === "vencimientos" && vencimientos.data != null && !vencimientos.data.desde.startsWith(`${selectedYear}-`);

  const dayMap = useMemo(
    () =>
      modo === "vencimientos"
        ? dayMapFromVencimientos(vencimientos.data)
        : dayMapFromTrends(publicaciones.data?.series),
    [modo, vencimientos.data, publicaciones.data],
  );

  const availableYears = useMemo(() => {
    if (modo === "vencimientos") {
      const years: number[] = [];
      for (let y = currentYear - VENCIMIENTOS_ANIOS_ATRAS; y <= currentYear + VENCIMIENTOS_ANIOS_ADELANTE; y++) {
        years.push(y);
      }
      return years;
    }
    const years = new Set<number>();
    for (const key of dayMap.keys()) years.add(parseInt(key.slice(0, 4), 10));
    const sorted = Array.from(years).sort((a, b) => a - b);
    return sorted.length > 0 ? sorted : [currentYear];
  }, [modo, dayMap, currentYear]);

  // Sin ningún día con dato no se pinta una rejilla de ceros: la tarjeta cae
  // en su estado vacío, que dice lo mismo sin parecer una medición.
  const { weeks, months } = useMemo(
    // eslint-disable-next-line react-hooks/purity -- la rejilla marca el día de hoy
    () => (dayMap.size === 0 ? { weeks: [], months: [] } : buildCalendarGrid(dayMap, selectedYear, new Date())),
    [dayMap, selectedYear],
  );
  const proximos7 = useMemo(
    () => sieteDias(hoy, fueraDelAnio ? rangoSieteDias.data : vencimientos.data),
    [hoy, fueraDelAnio, rangoSieteDias.data, vencimientos.data],
  );
  const monthlyData = useMemo(() => monthlyFromDays(dayMap, selectedYear), [dayMap, selectedYear]);
  const dowData = useMemo(() => dowFromDays(dayMap, selectedYear), [dayMap, selectedYear]);

  return {
    modo,
    setModo,
    weeks,
    months,
    proximos7,
    monthlyData,
    dowData,
    availableYears,
    selectedYear,
    setSelectedYear,
    vencimientos: vencimientos.data,
    isLoading: activa.isLoading || deOtroAnio,
    error: activa.error,
    /** Reintenta la consulta de la métrica activa (el «Reintentar» del error). */
    refetch: () => void activa.refetch(),
  };
}
