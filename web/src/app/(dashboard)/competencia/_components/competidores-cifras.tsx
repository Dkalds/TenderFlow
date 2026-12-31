"use client";

/**
 * Las cifras del mercado competitivo, cada una con su dibujo.
 *
 * Un número suelto obliga a saber de memoria si es mucho o poco: un HHI de 531
 * no dice nada hasta que se ve en qué zona de la regla cae. Por eso cada celda
 * lleva debajo el gráfico mínimo que la sitúa.
 *
 * «Oferta única» y «Adjudicaciones a pymes» dependen de un dato que no todas las
 * fuentes traen, y reciben el mismo trato que en `/resumen`: con cobertura
 * insuficiente no se pinta un número atenuado, se dice qué falta. Y «Cuándo se
 * adjudica» es lo que antes ocupaba una pestaña con dos ejes Y: doce columnas
 * bastan para ver en qué mes se concentra el año.
 *
 * El HHI de aquí es el del ámbito filtrado entero (`/analytics/competitors`,
 * que sí sigue la barra). Su zona sale de los umbrales compartidos de
 * `_hooks/mercado-segmentos.ts`, los mismos con los que «Concentración por
 * segmento» (`/competitive/hhi`) califica cada segmento: una sola regla para
 * las dos lecturas del mismo índice.
 */

import { ROTULO_DATO, StatCell, StatStrip } from "@/components/console/panel";
import { GlosarioHint } from "@/components/ui/glosario-hint";
import { Skeleton } from "@/components/ui/skeleton";
import { celdaSaludPorPct } from "@/lib/cobertura";
import { EMPTY, formatCurrency, formatNumber } from "@/lib/utils";

import { mesPico, type EstacionalidadPoint } from "../_hooks/competidores-series";
import type { CompetitorsData } from "../_hooks/competidores-types";
import { etiquetaHhi } from "../_hooks/mercado-segmentos";
import { BarraPct } from "@/components/console/dibujos";
import { ReglaHhi } from "./regla-hhi";

const MESES_LARGOS = [
  "enero",
  "febrero",
  "marzo",
  "abril",
  "mayo",
  "junio",
  "julio",
  "agosto",
  "septiembre",
  "octubre",
  "noviembre",
  "diciembre",
];

/** Adjudicaciones por mes del año, con el mes de más actividad en primario. */
function CeldaMeses({ meses, isLoading }: { meses: EstacionalidadPoint[]; isLoading: boolean }) {
  const pico = mesPico(meses);
  return (
    <div data-slot="stat-cell" className="bg-card min-w-0 px-4 py-3">
      <div className="mb-1 flex items-baseline justify-between gap-2">
        <span className={ROTULO_DATO}>Cuándo se adjudica</span>
      </div>
      {isLoading ? (
        <Skeleton className="h-12 w-full rounded-sm" />
      ) : pico == null ? (
        <p className="text-tf-meta text-muted-foreground py-3">Sin adjudicaciones fechadas en el ámbito.</p>
      ) : (
        <>
          <svg
            role="img"
            aria-label={`Adjudicaciones por mes del año: el máximo es ${MESES_LARGOS[pico.indice]}, con ${formatNumber(pico.count)}`}
            className="h-9 w-full"
            viewBox="0 0 120 36"
            preserveAspectRatio="none"
          >
            {meses.map((mes, i) => {
              const alto = Math.max(1, (mes.count / pico.count) * 36);
              return (
                <rect
                  key={mes.mes}
                  x={i * 10 + 1}
                  y={36 - alto}
                  width="8"
                  height={alto}
                  fill="hsl(var(--primary))"
                  fillOpacity={i === pico.indice ? 1 : 0.32}
                />
              );
            })}
          </svg>
          <div aria-hidden="true" className="text-tf-micro text-muted-foreground mt-0.5 grid grid-cols-12 text-center">
            {meses.map((mes) => (
              <span key={mes.mes}>{mes.mes.charAt(0)}</span>
            ))}
          </div>
          <p className="text-tf-meta text-muted-foreground mt-1">Más en {MESES_LARGOS[pico.indice]}</p>
        </>
      )}
    </div>
  );
}

export function CompetidoresCifras({
  data,
  meses,
  isLoading,
}: {
  data: CompetitorsData | undefined;
  meses: EstacionalidadPoint[];
  isLoading: boolean;
}) {
  const ofertaUnica = celdaSaludPorPct(
    data?.pct_oferta_unica,
    data?.cobertura_ofertas_pct,
    "licitaciones con un solo ofertante",
  );
  const conOfertaUnica = ofertaUnica.value !== EMPTY && data?.pct_oferta_unica != null;
  const pymes = celdaSaludPorPct(
    data?.pct_pyme_declaradas,
    data?.cobertura_pyme_pct,
    "de las que dicen el tamaño de la empresa",
  );
  // Sin adjudicaciones en el ámbito la API manda sus valores por defecto (0):
  // no es un mercado sin concentración, es un ámbito vacío.
  const vacio = !data || data.total_adjudicaciones === 0;

  // Tira quieta: las cifras aparecen a la vez, sin entrada escalonada. Es una
  // tira que se consulta a diario, y escalonarla animaba justo el dato que se
  // vino a leer.
  return (
    // El destacado ocupa dos columnas y deja pares las demás: en móvil la última
    // no tiene que estirarse, que es lo que hace la tira con cinco celdas.
    <StatStrip columns={6} className="max-md:[&>*:last-child:nth-child(odd)]:col-span-1">
      <StatCell
        destacado
        className="col-span-2"
        label="Importe adjudicado"
        value={vacio ? EMPTY : formatCurrency(data.importe_total)}
        hint={
          vacio
            ? undefined
            : `${formatNumber(data.total_adjudicaciones)} adjudicaciones · ${formatNumber(data.total_empresas)} empresas`
        }
        loading={isLoading}
      />
      <CeldaMeses meses={meses} isLoading={isLoading} />
      <StatCell
        label="Concentración (HHI)"
        badge={<GlosarioHint termino="hhi" />}
        // El índice es un entero por definición; los decimales son ruido de la suma.
        value={vacio ? EMPTY : formatNumber(Math.round(data.hhi))}
        grafico={vacio ? undefined : <ReglaHhi hhi={data.hhi} />}
        hint={vacio ? undefined : etiquetaHhi(data.hhi)}
        loading={isLoading}
      />
      <StatCell
        label="Oferta única"
        badge={<GlosarioHint termino="oferta_unica" />}
        value={ofertaUnica.value}
        grafico={conOfertaUnica ? <BarraPct pct={data.pct_oferta_unica} /> : undefined}
        // Mientras carga no hay cobertura que juzgar: sin esto la celda decía
        // «sin cobertura medida» antes de saber si la había.
        hint={isLoading ? undefined : ofertaUnica.hint}
        loading={isLoading}
      />
      <StatCell
        label="Adjudicaciones a pymes"
        badge={<GlosarioHint termino="pyme" />}
        value={pymes.value}
        grafico={
          pymes.value !== EMPTY && data?.pct_pyme_declaradas != null ? (
            <BarraPct pct={data.pct_pyme_declaradas} />
          ) : undefined
        }
        hint={isLoading ? undefined : pymes.hint}
        loading={isLoading}
      />
    </StatStrip>
  );
}
