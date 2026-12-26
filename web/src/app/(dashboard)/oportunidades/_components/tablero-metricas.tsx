"use client";

import { BarraPct, BarraTramos } from "@/components/console/dibujos";
import { StatCell } from "@/components/console/panel";
import { perdidasAnteOtro } from "@/lib/motivos-perdida";
import { etiquetaTrimestre, previsionOrdenada } from "@/lib/pipeline-ponderado";
import { EMPTY, formatCompactCurrency, formatNumber, trimestreDe } from "@/lib/utils";
import { esTerminal, type PursuitMetrics } from "@/hooks/use-pursuits";

/**
 * La tira del tablero.
 *
 * La versión anterior enseñaba el embudo **acumulado** de la organización
 * —toda oportunidad creada alguna vez, toda la que llegó a presentarse— encima
 * de unos carriles que contaban el **estado actual**. Las dos cifras eran
 * correctas y no cuadraban entre sí, así que cada una llevaba debajo un matiz
 * explicando por qué no había que compararlas con lo de abajo.
 *
 * Esto cuenta lo mismo que el tablero: lo que hay abierto ahora. `/pursuits/metrics`
 * ya devolvía `pipeline_value_eur`, `pipeline_sin_importe` y
 * `prevision_trimestral` y la pantalla no los pintaba.
 *
 * `pipeline_sin_importe` va en ámbar porque no es una cifra de negocio, es un
 * hueco de dato: esas oportunidades quedan fuera de las dos primeras columnas y
 * quien mira la tira tiene que saber cuánto le falta para fiarse de ellas.
 *
 * La previsión es la del **trimestre en curso**, como en el Resumen, y su barra
 * lo sitúa entre los demás trimestres previstos. Coger la última clave del mapa
 * rotulaba «del trimestre» el dato del más lejano.
 *
 * Las celdas son `StatCell`, el KPI canónico; la tira va de borde a borde bajo
 * la cabecera, por eso no es un `StatStrip` (que lleva marco y radio).
 *
 * Esto es **el resumen**, no el informe: cuatro cifras sobre el tablero que se
 * está mirando. La vista completa de `GET /pursuits/metrics` —funnel con sus
 * tasas de conversión, valor ponderado con supuestos, pérdidas por motivo,
 * calidad del Radar y selector de periodo— es Oportunidades › **Rendimiento**
 * (`_components/rendimiento-view.tsx`). Si hace falta una cifra más aquí, casi
 * siempre lo que hace falta es abrir aquélla.
 */
export function TableroMetricas({
  metrics,
  cargando,
  ahora,
}: {
  metrics: PursuitMetrics | undefined;
  cargando: boolean;
  /** Inyectable en los tests: decide cuál es el trimestre en curso. */
  ahora?: Date;
}) {
  // eslint-disable-next-line react-hooks/purity
  const actual = trimestreDe(ahora ?? new Date(Date.now()));
  const trimestres = metrics ? previsionOrdenada(metrics) : [];
  const enCurso = trimestres.find((t) => t.clave === actual);
  const proximo = trimestres.find((t) => t.clave > actual);
  const previsto = trimestres.reduce((suma, t) => suma + t.valor, 0);
  // Los estados no se solapan: las abiertas son el universo del hueco de importe.
  const abiertas = (metrics?.oportunidades_por_estado ?? [])
    .filter((fila) => !esTerminal(fila.estado))
    .reduce((suma, fila) => suma + fila.n, 0);
  const perdidas = metrics ? perdidasAnteOtro(metrics) : 0;
  const resueltas = metrics ? metrics.pursuits_won + perdidas : 0;

  return (
    <section
      aria-label="Pipeline de la organización"
      className="border-divider bg-divider grid flex-none grid-cols-2 gap-px border-b lg:grid-cols-4"
    >
      <StatCell
        label="Valor del pipeline"
        hint="Oferta o licitación, ponderada por fase"
        value={metrics ? formatCompactCurrency(metrics.pipeline_value_eur) : EMPTY}
        loading={cargando}
      />
      <StatCell
        label="Previsión del trimestre"
        hint={
          enCurso
            ? `${enCurso.etiqueta}, ponderada por fase`
            : proximo
              ? `Lo próximo, ${formatCompactCurrency(proximo.valor)} en ${proximo.etiqueta}`
              : `Nada con fecha en ${etiquetaTrimestre(actual)}`
        }
        value={enCurso ? formatCompactCurrency(enCurso.valor) : EMPTY}
        loading={cargando}
        grafico={
          previsto > 0 ? (
            <BarraTramos
              tramos={trimestres.map((t) => ({
                clave: t.clave,
                pct: (t.valor / previsto) * 100,
                color: t.clave === actual ? "hsl(var(--primary))" : "hsl(var(--primary) / 0.35)",
              }))}
            />
          ) : undefined
        }
      />
      <StatCell
        label="Sin importe publicado"
        hint={
          abiertas > 0
            ? `De ${formatNumber(abiertas)} abiertas; quedan fuera de las dos cifras`
            : "Licitaciones que quedan fuera de las dos cifras"
        }
        value={metrics ? formatNumber(metrics.pipeline_sin_importe) : EMPTY}
        loading={cargando}
        // Un cero no es un aviso ni un logro: solo se colorea lo que hay.
        tono={metrics?.pipeline_sin_importe ? "warning" : undefined}
        grafico={
          metrics && abiertas > 0 ? (
            <BarraPct pct={(metrics.pipeline_sin_importe / abiertas) * 100} color="hsl(var(--warning))" />
          ) : undefined
        }
      />
      <StatCell
        label="Ganadas · adjudicado"
        hint={
          resueltas > 0 && metrics
            ? `${formatNumber(metrics.pursuits_won)} ganadas y ${formatNumber(perdidas)} perdidas, histórico`
            : "Acumulado histórico de la organización"
        }
        value={
          metrics
            ? `${formatNumber(metrics.pursuits_won)} · ${formatCompactCurrency(metrics.awarded_amount_eur)}`
            : EMPTY
        }
        loading={cargando}
        tono={metrics?.pursuits_won ? "success" : undefined}
        grafico={
          resueltas > 0 && metrics ? (
            <BarraTramos
              tramos={[
                { clave: "won", pct: (metrics.pursuits_won / resueltas) * 100, color: "hsl(var(--success))" },
                { clave: "lost", pct: (perdidas / resueltas) * 100, color: "hsl(var(--muted-foreground) / 0.45)" },
              ]}
            />
          ) : undefined
        }
      />
    </section>
  );
}
