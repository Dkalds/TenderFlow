"use client";

/**
 * KPIs de cierre del Calendario (RFC ux-calendario #4) y la lista «Próximos 7
 * días», que es además el camino de teclado hacia los listados (las celdas del
 * heatmap no son paradas de tabulación).
 *
 * Todas las cifras vienen del backend: `kpis` se calcula relativo a HOY (fecha
 * UTC del servidor) y el día pico sobre la ventana del año elegido. Cada KPI
 * enlaza al listado exacto que cuenta, con el ámbito activo.
 */

import Link from "next/link";

import { EnlaceIr, SectionTitle, StatCell, StatStrip } from "@/components/console/panel";
import { useScopedHref } from "@/lib/filters";
import { cn, EMPTY, formatCurrency, formatDate, formatDiaCorto, formatNumber } from "@/lib/utils";

import { sumarDias, type DiaProximo, type VencimientosResponse } from "../_hooks/use-calendario-view";

/** Último día del mes de una fecha `YYYY-MM-DD`. */
function finDeMes(iso: string): string {
  const [y, m] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
}

function cierreHref(desde: string, hasta: string): string {
  return `/detalle?cierre_desde=${desde}&cierre_hasta=${hasta}`;
}

/** Al listado de lo que cuenta el titular de la vista: hoy y los seis días siguientes. */
export function EnlaceSieteDias({ kpis }: { kpis: VencimientosResponse["kpis"] | undefined }) {
  const scopedHref = useScopedHref();
  if (!kpis?.vencen_7d) return null;
  return (
    <EnlaceIr href={scopedHref(cierreHref(kpis.hoy, sumarDias(kpis.hoy, 6)))}>
      {kpis.vencen_7d === 1 ? "Verla" : "Verlas"}
    </EnlaceIr>
  );
}

export function CalendarioVencimientosKpis({
  data,
  isLoading,
}: {
  data: VencimientosResponse | undefined;
  isLoading: boolean;
}) {
  const scopedHref = useScopedHref();
  const kpis = data?.kpis;
  const hoy = kpis?.hoy;
  const pico = data?.dia_pico ?? null;
  const cargando = isLoading || !kpis;

  return (
    <StatStrip columns={4}>
      <StatCell
        // Un cero no merece el foco de la tira.
        destacado={(kpis?.vencen_hoy ?? 0) > 0}
        className="col-span-2"
        label="Vencen hoy"
        value={formatNumber(kpis?.vencen_hoy ?? 0)}
        href={hoy ? scopedHref(cierreHref(hoy, hoy)) : undefined}
        loading={cargando}
      />
      <StatCell
        label="Vencen este mes"
        hint="De hoy a fin de mes"
        value={formatNumber(kpis?.vencen_resto_mes ?? 0)}
        href={hoy ? scopedHref(cierreHref(hoy, finDeMes(hoy))) : undefined}
        loading={cargando}
      />
      <StatCell
        // Tras la protagonista quedan dos celdas: sin esto la última ocuparía otra fila entera.
        className="max-md:!col-span-1"
        label="Día con más cierres"
        value={pico ? formatDate(pico.fecha) : EMPTY}
        hint={
          pico
            ? `${formatNumber(pico.count)} cierres · ${formatCurrency(pico.importe)}`
            : "Sin cierres en el año elegido"
        }
        href={pico ? scopedHref(cierreHref(pico.fecha, pico.fecha)) : undefined}
        loading={cargando}
      />
    </StatStrip>
  );
}

const CASILLA = "flex min-h-11 flex-col gap-0.5 rounded-md border px-3 py-2";

/**
 * Hoy y los seis días siguientes, con sus cierres, sea cual sea el año de la
 * rejilla. La barra mide cada día contra el más cargado de los siete.
 */
export function ProximosSieteDias({ dias }: { dias: DiaProximo[] }) {
  const scopedHref = useScopedHref();
  if (dias.length === 0) return null;
  const maximo = Math.max(1, ...dias.map((d) => d.count));

  return (
    <section aria-labelledby="proximos-7-dias" className="border-divider mt-5 border-t pt-4">
      <SectionTitle id="proximos-7-dias">Próximos 7 días</SectionTitle>
      <ul className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
        {dias.map((d, i) => {
          // Medianoche local: `new Date("2026-12-21")` a secas es UTC y, al oeste, el día anterior.
          const dia = i === 0 ? "Hoy" : formatDiaCorto(new Date(`${d.fecha}T00:00:00`));
          const contenido = (
            <>
              <span className="text-tf-meta text-muted-foreground">{dia}</span>{" "}
              <span
                className={cn(
                  "tf-tnum font-display text-tf-title font-semibold",
                  d.count === 0 && "text-muted-foreground",
                )}
              >
                {formatNumber(d.count)}
              </span>
              <span aria-hidden="true" className="bg-muted mt-1 block h-1 w-full overflow-hidden rounded-full">
                <span
                  className="bg-primary block h-full w-full origin-left"
                  style={{ transform: `scaleX(${d.count / maximo})` }}
                />
              </span>
            </>
          );
          return (
            <li key={d.fecha}>
              {d.count > 0 ? (
                <Link
                  href={scopedHref(cierreHref(d.fecha, d.fecha))}
                  aria-label={`${dia} ${formatNumber(d.count)} ${d.count === 1 ? "cierre" : "cierres"}. Ver licitaciones`}
                  className={cn(
                    CASILLA,
                    "border-divider hover:bg-primary-hover focus-visible:ring-ring transition-colors focus-visible:ring-2 focus-visible:outline-none",
                  )}
                >
                  {contenido}
                </Link>
              ) : (
                <span className={cn(CASILLA, "border-divider-subtle")}>{contenido}</span>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
