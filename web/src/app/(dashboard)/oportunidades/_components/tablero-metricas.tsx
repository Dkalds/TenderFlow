"use client";

import { Skeleton } from "@/components/ui/skeleton";
import { perdidasAnteOtro } from "@/lib/motivos-perdida";
import { etiquetaTrimestre, previsionOrdenada } from "@/lib/pipeline-ponderado";
import { cn, EMPTY, formatCompactCurrency, formatNumber, trimestreDe } from "@/lib/utils";
import { esTerminal, type PursuitMetrics } from "@/hooks/use-pursuits";

/**
 * La tira del tablero, en una línea: el tablero es lo que se viene a mirar y la
 * tira no le quita alto a las tarjetas.
 *
 * Cuenta lo mismo que el tablero, lo que hay abierto ahora, y no el embudo
 * acumulado de la organización: aquél no cuadra con el recuento de las columnas
 * que tiene debajo.
 *
 * `pipeline_sin_importe` va en ámbar y solo cuando lo hay: no es una cifra de
 * negocio, es un hueco de dato. Esas oportunidades quedan fuera del valor y de
 * la previsión, y quien mira la tira tiene que saber cuánto le falta para
 * fiarse de ellas.
 *
 * La previsión es la del **trimestre en curso**, como en el Resumen. Coger la
 * última clave del mapa rotulaba «del trimestre» el dato del más lejano.
 *
 * Esto es **el resumen**, no el informe. La vista completa de
 * `GET /pursuits/metrics` —funnel con sus tasas de conversión, valor ponderado
 * con supuestos, reparto por trimestres, pérdidas por motivo y selector de
 * periodo— es Oportunidades › **Rendimiento** (`_components/rendimiento-view.tsx`).
 * Si hace falta una cifra más aquí, casi siempre lo que hace falta es abrir
 * aquélla.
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
  // Los estados no se solapan: las abiertas son el universo del hueco de importe.
  const abiertas = (metrics?.oportunidades_por_estado ?? [])
    .filter((fila) => !esTerminal(fila.estado))
    .reduce((suma, fila) => suma + fila.n, 0);
  const perdidas = metrics ? perdidasAnteOtro(metrics) : 0;
  const sinImporte = metrics?.pipeline_sin_importe ?? 0;

  return (
    <section
      aria-label="Pipeline de la organización"
      className="border-divider bg-card flex flex-none flex-wrap items-baseline gap-x-8 gap-y-1 border-b px-4 py-2 max-md:justify-between"
    >
      <Cifra
        label="Valor del pipeline"
        corto="Pipeline"
        value={metrics ? formatCompactCurrency(metrics.pipeline_value_eur) : EMPTY}
        nota="Oferta o presupuesto sin IVA, ponderado por fase"
        cargando={cargando}
      />
      <Cifra
        label="Previsión del trimestre"
        corto="Trimestre"
        value={enCurso ? formatCompactCurrency(enCurso.valor) : EMPTY}
        nota={
          !metrics
            ? "No se pudo cargar"
            : enCurso
              ? `${enCurso.etiqueta}, ponderada por fase`
              : proximo
                ? `Lo próximo, ${formatCompactCurrency(proximo.valor)} en ${proximo.etiqueta}`
                : `Nada con fecha en ${etiquetaTrimestre(actual)}`
        }
        // Una raya a solas no dice por qué falta la cifra.
        notaSiempre={!enCurso}
        cargando={cargando}
      />
      <Cifra
        label="Ganado"
        value={metrics ? formatCompactCurrency(metrics.awarded_amount_eur) : EMPTY}
        nota={
          metrics && metrics.pursuits_won + perdidas > 0
            ? `${formatNumber(metrics.pursuits_won)} ${metrics.pursuits_won === 1 ? "ganada" : "ganadas"} y ${formatNumber(perdidas)} ${perdidas === 1 ? "perdida" : "perdidas"}, histórico`
            : "Acumulado histórico de la organización"
        }
        cargando={cargando}
        className="max-md:hidden"
      />
      {sinImporte > 0 ? (
        <p className="text-warning text-tf-meta font-medium max-md:basis-full md:ml-auto">
          {formatNumber(sinImporte)} de {formatNumber(abiertas)} abiertas sin importe comparable, fuera del valor y la
          previsión
        </p>
      ) : null}
    </section>
  );
}

/** La nota va siempre en el texto para el lector; a la vista, donde hay sitio. */
function Cifra({
  label,
  corto,
  value,
  nota,
  notaSiempre = false,
  cargando,
  className,
}: {
  label: string;
  /** El rótulo en móvil, donde el largo no cabe junto a la otra cifra. */
  corto?: string;
  value: string;
  nota: string;
  notaSiempre?: boolean;
  cargando: boolean;
  className?: string;
}) {
  return (
    <div data-slot="cifra" className={cn("text-tf-meta text-muted-foreground flex items-baseline gap-2", className)}>
      <span className={cn("whitespace-nowrap", corto && "max-md:hidden")}>{label}</span>
      {corto ? <span className="md:hidden">{corto}</span> : null}
      {cargando ? (
        <Skeleton className="h-4 w-16 self-center rounded-sm" />
      ) : (
        <>
          <span className="tf-tnum text-tf-lede text-foreground font-semibold whitespace-nowrap">{value}</span>
          <span className={cn("text-tf-micro", !notaSiempre && "sr-only 2xl:not-sr-only")}>{nota}</span>
        </>
      )}
    </div>
  );
}
