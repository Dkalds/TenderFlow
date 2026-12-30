"use client";

import { ROTULO_DATO } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { perdidasAnteOtro } from "@/lib/motivos-perdida";
import { etiquetaTrimestre, previsionOrdenada } from "@/lib/pipeline-ponderado";
import { cn, EMPTY, formatCompactCurrency, formatNumber, trimestreDe } from "@/lib/utils";
import { esTerminal, type PursuitMetrics } from "@/hooks/use-pursuits";

/**
 * La tira del tablero: tres cifras sueltas sobre el fondo, sin caja, y la del
 * pipeline por delante. Debajo está lo denso; esto es lo que se lee de lejos.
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
      className="grid flex-none grid-cols-2 gap-x-6 gap-y-2 px-4 pt-3 pb-3 md:flex md:gap-x-12 md:px-6 md:pt-4"
    >
      <Cifra
        label="Valor del pipeline"
        value={metrics ? formatCompactCurrency(metrics.pipeline_value_eur) : EMPTY}
        nota="Oferta o presupuesto sin IVA, ponderado por fase"
        cargando={cargando}
        destacada
      />
      <Cifra
        label="Previsión del trimestre"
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
        <p className="text-warning text-tf-meta font-medium text-pretty max-md:col-span-2 md:ml-auto md:max-w-[17rem] md:self-end">
          {formatNumber(sinImporte)} de {formatNumber(abiertas)} abiertas sin importe comparable, fuera del valor y la
          previsión
        </p>
      ) : null}
    </section>
  );
}

function Cifra({
  label,
  value,
  nota,
  cargando,
  destacada = false,
  className,
}: {
  label: string;
  value: string;
  nota: string;
  cargando: boolean;
  /** La que se viene a mirar: una talla por encima de las otras. */
  destacada?: boolean;
  className?: string;
}) {
  const talla = destacada ? "text-tf-display md:text-tf-hero" : "text-tf-display";
  return (
    // `justify-between`: con dos tallas, los rótulos y las notas quedan a la misma altura.
    <div data-slot="cifra" className={cn("flex min-w-0 flex-col justify-between gap-1", className)}>
      <span className={ROTULO_DATO}>{label}</span>
      {cargando ? (
        <span className={cn("flex h-[1lh] items-center", talla)}>
          <Skeleton className="h-[0.7em] w-28 rounded-sm" />
        </span>
      ) : (
        <span className={cn("tf-tnum font-display font-semibold whitespace-nowrap", talla)}>{value}</span>
      )}
      <span className="text-muted-foreground text-tf-meta text-pretty">{cargando ? "\u00a0" : nota}</span>
    </div>
  );
}
