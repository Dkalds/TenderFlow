"use client";

/**
 * El heatmap anual del Calendario: una columna por semana, siete filas
 * Lun→Dom. Pinta cierres de plazo (vista principal) o publicaciones.
 *
 * La escala es de un solo tono y sus cortes salen de los propios días: cuatro
 * tramos que se reparten los días con actividad. Con cortes fijos (hasta «51+»)
 * un año de uno a siete cierres diarios se pintaba entero en los dos tonos más
 * claros. La leyenda escribe el rango de cada tramo y cada celda lleva su fecha
 * y su conteo exacto —en la `Pista` al pasar el puntero y como nombre
 * accesible—, así que la cifra nunca aparece sin decir de qué día es (ADR-014).
 *
 * En la vista de vencimientos, un día con cierres es un enlace al listado de
 * esas licitaciones (con el ámbito activo). Esos enlaces NO son paradas de
 * tabulación —365 harían la tarjeta intransitable—: el camino de teclado es la
 * lista «Próximos 7 días» y el día pico, que enlazan a lo mismo. Hoy lleva un
 * anillo y los seis días siguientes, uno más fino.
 */

import { Fragment, useMemo, type ReactNode } from "react";
import Link from "next/link";

import { Panel, PanelEmpty, PanelLoading, PanelTitle } from "@/components/console/panel";
import { Pista } from "@/components/ui/pista";
import { useScopedHref } from "@/lib/filters";
import { cn, formatDate, formatNumber } from "@/lib/utils";

import {
  DAY_LABELS,
  cierreHref,
  type CalendarioModo,
  type CalendarWeek,
  type DayCell,
  type MonthLabel,
} from "../_hooks/use-calendario-view";

const RAMPA = ["bg-primary-ramp-1", "bg-primary-ramp-2", "bg-primary-ramp-3", "bg-primary-ramp-4"] as const;
const VACIA = "bg-muted";

interface Tramo {
  desde: number;
  hasta: number;
  clase: string;
}

/** Los cuatro tramos, por cuartiles de los días con actividad; menos si no hay cuatro valores distintos. */
function tramosDe(weeks: CalendarWeek[]): Tramo[] {
  const cuentas = weeks
    .flatMap((w) => w.days.map((d) => d?.count ?? 0))
    .filter((n) => n > 0)
    .sort((a, b) => a - b);
  if (cuentas.length === 0) return [];
  const topes = [0.25, 0.5, 0.75, 1].map((q) => cuentas[Math.ceil(q * cuentas.length) - 1]);
  const unicos = [...new Set(topes)];
  return unicos.map((hasta, i) => ({
    desde: i === 0 ? 1 : unicos[i - 1] + 1,
    hasta,
    // El tramo más alto lleva siempre el tono más oscuro.
    clase: RAMPA[RAMPA.length - unicos.length + i],
  }));
}

const TEXTOS: Record<CalendarioModo, { titulo: string; unidad: string; descripcion: string }> = {
  vencimientos: {
    titulo: "Cierres de plazo",
    unidad: "cierres",
    descripcion: "Pulsa un día para ver qué cierra. Hoy y los próximos 7 días van con anillo.",
  },
  publicaciones: {
    titulo: "Publicaciones por día",
    unidad: "publicaciones",
    descripcion: "Licitaciones publicadas cada día.",
  },
};

function Celda({
  cell,
  clase,
  modo,
  scopedHref,
}: {
  cell: DayCell;
  /** El tono de su tramo. */
  clase: string;
  modo: CalendarioModo;
  /** Resuelto una vez en la tarjeta: 365 celdas no abren 365 suscripciones a la URL. */
  scopedHref: (path: string) => string;
}) {
  const etiqueta = `${formatDate(cell.dateStr)}: ${cell.count} ${TEXTOS[modo].unidad}${cell.esHoy ? " (hoy)" : ""}`;
  const clases = cn(
    "block aspect-square rounded-sm",
    clase,
    cell.esHoy && "ring-foreground ring-offset-card ring-2 ring-offset-1",
    !cell.esHoy && cell.proximos7 && modo === "vencimientos" && "ring-foreground ring-1",
  );
  if (modo === "vencimientos" && cell.count > 0) {
    return (
      <Pista contenido={etiqueta}>
        <Link
          href={scopedHref(cierreHref(cell.dateStr))}
          tabIndex={-1}
          aria-label={`${etiqueta}. Ver licitaciones`}
          className={cn(clases, "transition-opacity hover:opacity-75")}
        />
      </Pista>
    );
  }
  return (
    <Pista contenido={etiqueta}>
      <div role="img" aria-label={etiqueta} className={clases} />
    </Pista>
  );
}

function Leyenda({ tramos, unidad }: { tramos: Tramo[]; unidad: string }) {
  const rango = (t: Tramo) =>
    t.desde === t.hasta ? formatNumber(t.hasta) : `${formatNumber(t.desde)}-${formatNumber(t.hasta)}`;
  return (
    <ul
      aria-label={`Escala, en ${unidad} al día`}
      className="text-tf-meta text-muted-foreground mt-3 flex flex-wrap items-center gap-x-4 gap-y-1"
    >
      {[{ clase: VACIA, texto: "0" }, ...tramos.map((t) => ({ clase: t.clase, texto: rango(t) }))].map((t) => (
        <li key={t.texto} className="flex items-center gap-1.5">
          <span aria-hidden="true" className={cn("size-3.5 rounded-sm", t.clase)} />
          <span className="tf-tnum">{t.texto}</span>
        </li>
      ))}
      <li>{unidad} al día</li>
    </ul>
  );
}

export function CalendarioHeatmap({
  weeks,
  months,
  selectedYear,
  modo = "publicaciones",
  isLoading,
  children,
}: {
  weeks: CalendarWeek[];
  months: MonthLabel[];
  selectedYear: number;
  modo?: CalendarioModo;
  isLoading: boolean;
  /** Bajo el mapa: la lista de los próximos siete días. */
  children?: ReactNode;
}) {
  const textos = TEXTOS[modo];
  const scopedHref = useScopedHref();
  const tramos = useMemo(() => tramosDe(weeks), [weeks]);
  const claseDe = (count: number) => (count === 0 ? VACIA : (tramos.find((t) => count <= t.hasta)?.clase ?? VACIA));
  const mesEn = new Map(months.map((m) => [m.weekIdx, m.label]));

  return (
    <Panel className="min-w-0">
      <PanelTitle title={`${textos.titulo} en ${selectedYear}`} className="mb-1" />
      <p className="text-tf-meta text-muted-foreground mb-3">{textos.descripcion}</p>
      {isLoading ? (
        <PanelLoading height={220} />
      ) : weeks.length > 0 ? (
        <>
          <div className="-mx-1 overflow-x-auto px-1 pb-1">
            <div
              className="grid min-w-full items-center gap-[3px]"
              style={{ gridTemplateColumns: `2rem repeat(${weeks.length}, minmax(0.75rem, 1fr))` }}
            >
              <span />
              {weeks.map((_, i) => (
                // Ancho cero: el rótulo del mes se apoya en su semana sin ensancharla.
                <span key={i} className="text-tf-micro text-muted-foreground w-0 whitespace-nowrap">
                  {mesEn.get(i)}
                </span>
              ))}
              {DAY_LABELS.map((dayLabel, dayIdx) => (
                <Fragment key={dayLabel}>
                  <span className="text-tf-micro text-muted-foreground leading-none">
                    {dayIdx % 2 === 0 ? dayLabel : ""}
                  </span>
                  {weeks.map((week, weekIdx) => {
                    const cell = week.days[dayIdx];
                    if (!cell) return <span key={weekIdx} />;
                    return (
                      <Celda
                        key={weekIdx}
                        cell={cell}
                        clase={claseDe(cell.count)}
                        modo={modo}
                        scopedHref={scopedHref}
                      />
                    );
                  })}
                </Fragment>
              ))}
            </div>
          </div>
          <Leyenda tramos={tramos} unidad={textos.unidad} />
          {children}
        </>
      ) : (
        <PanelEmpty
          size="sm"
          title={`Sin ${textos.unidad} en ${selectedYear}`}
          hint="Prueba con otro año o amplía el ámbito."
        />
      )}
    </Panel>
  );
}
