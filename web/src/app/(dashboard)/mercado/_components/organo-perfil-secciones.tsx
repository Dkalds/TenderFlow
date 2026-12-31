"use client";

/**
 * Las tres secciones del perfil que no son cifras: quién le gana los contratos,
 * cuándo publica y sus licitaciones mejor puntuadas.
 */

import dynamic from "next/dynamic";

import type { EstacionalidadEntry } from "@/components/charts/organos-charts";
import { CotaScore } from "@/components/console/chip-banda";
import { BarraReparto, Muestra } from "@/components/console/dibujos";
import { PanelLoading, SectionTitle } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Pista } from "@/components/ui/pista";
import { SERIE_RESTO } from "@/lib/chart-colors";
import { formatCurrency, formatDate, formatNumber, formatPercent } from "@/lib/utils";

import type { Adjudicatario, TopScoredItem } from "../_hooks/use-organos-view";

const OrganosEstacionalidadChart = dynamic(
  () => import("@/components/charts/organos-charts").then((m) => ({ default: m.OrganosEstacionalidadChart })),
  { ssr: false, loading: () => <PanelLoading height={ALTO_MESES} /> },
);

const ALTO_MESES = 150;

/** Cuántos adjudicatarios llevan nombre en la barra; el resto se agrupa. */
const ADJUDICATARIOS_CON_NOMBRE = 5;

/** Cuántas de las mejor puntuadas se enseñan en el perfil. */
const PUNTUADAS_EN_PERFIL = 3;

/** La cuota del importe adjudicado, como barra apilada al 100 % con su leyenda. */
export function AdjudicatariosCuota({ adjudicatarios }: { adjudicatarios: Adjudicatario[] }) {
  const total = adjudicatarios.reduce((suma, a) => suma + a.importe, 0);
  // La API los ordena por contratos y aquí se reparte el importe: sin reordenar,
  // el grupo «Otros» se tragaba a alguno de los mayores.
  const porImporte = [...adjudicatarios].sort((a, b) => b.importe - a.importe);
  const conNombre = porImporte.slice(0, ADJUDICATARIOS_CON_NOMBRE);
  const resto = porImporte.slice(ADJUDICATARIOS_CON_NOMBRE);
  const restoImporte = resto.reduce((suma, a) => suma + a.importe, 0);
  const tramos = [
    // Un solo tono que se aclara con el puesto, como el reparto por comunidad.
    ...conNombre.map((a, i) => ({
      nombre: a.nombre,
      importe: a.importe,
      color: `hsl(var(--chart-1) / ${1 - i * 0.18})`,
    })),
    ...(resto.length > 0
      ? [
          {
            nombre: `Otros ${formatNumber(resto.length)} adjudicatarios`,
            importe: restoImporte,
            color: SERIE_RESTO,
          },
        ]
      : []),
  ].map((t) => ({ ...t, pct: total > 0 ? (t.importe / total) * 100 : 0 }));

  return (
    <section>
      <SectionTitle as="h3" hint={`entre sus ${formatNumber(adjudicatarios.length)} primeros adjudicatarios`}>
        Quién le gana los contratos
      </SectionTitle>
      {total > 0 ? (
        <>
          <BarraReparto tramos={tramos} />
          <ol className="mt-2 space-y-1">
            {tramos.map((t) => (
              <li key={t.nombre} className="text-tf-meta flex items-center gap-2">
                <Muestra color={t.color} />
                <span className="min-w-0 flex-1 truncate font-medium">{t.nombre}</span>
                <span className="tf-tnum text-muted-foreground flex-none">{formatCurrency(t.importe)}</span>
                <span className="tf-tnum w-9 flex-none text-right font-semibold">{formatPercent(t.pct, 0)}</span>
              </li>
            ))}
          </ol>
        </>
      ) : (
        <p className="text-tf-meta text-muted-foreground">Sin importes adjudicados en el ámbito actual.</p>
      )}
    </section>
  );
}

export function CuandoPublica({ estacionalidad }: { estacionalidad: EstacionalidadEntry[] }) {
  return (
    <section>
      <SectionTitle as="h3" hint="media de licitaciones de cada mes">
        Cuándo publica
      </SectionTitle>
      <OrganosEstacionalidadChart data={estacionalidad} height={ALTO_MESES} />
    </section>
  );
}

/**
 * Las mejor puntuadas: cada una abre su ficha, como en el resto de listas. El color de la cota sale de la
 * **banda que da la API**, la misma que colorea el Radar.
 */
export function MejorPuntuadas({
  items,
  truncado = false,
  corte = null,
}: {
  items: TopScoredItem[];
  /** El ranking no puntuó todas las licitaciones del órgano, solo las más recientes. */
  truncado?: boolean;
  /** Con `truncado`, la fecha de publicación desde la que (hacia atrás) ya no entran. */
  corte?: string | null;
}) {
  const visibles = items.slice(0, PUNTUADAS_EN_PERFIL);
  return (
    <section>
      <SectionTitle
        as="h3"
        // La ficha a la que enlazan puntúa con tu perfil: sin decirlo, la misma licitación tiene dos notas.
        hint={
          items.length
            ? `${formatNumber(visibles.length)} de ${formatNumber(items.length)}, sin contar tu perfil`
            : undefined
        }
      >
        Mejor puntuadas
      </SectionTitle>
      {items.length ? null : (
        <p className="text-tf-meta text-muted-foreground">Ninguna puntuada en el tramo que entra en el ranking.</p>
      )}
      <ul className="space-y-1.5" hidden={!items.length}>
        {visibles.map((s) => {
          const titulo = s.titulo ?? s.id_externo;
          return (
            <li key={s.id_externo} className="text-tf-meta flex items-start gap-2">
              <span className="flex-none">
                <span className="sr-only">Puntuación, banda {s.banda ?? "sin puntuar"}: </span>
                <CotaScore score={s.score} banda={s.banda} />
              </span>
              <div className="min-w-0 flex-1">
                <Pista contenido={titulo}>
                  <EnlaceFicha
                    idExterno={s.id_externo}
                    className="hover:text-primary line-clamp-2 font-medium transition-colors"
                  >
                    <TituloLicitacion titulo={titulo} />
                  </EnlaceFicha>
                </Pista>
                {s.importe != null && (
                  <span className="tf-tnum text-muted-foreground block">{formatCurrency(s.importe)}</span>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {truncado ? (
        <p className="text-tf-micro text-muted-foreground mt-2">
          {corte
            ? `Puntuadas entre las publicadas después del ${formatDate(corte)}.`
            : "Puntuadas entre las que tienen fecha de publicación."}
        </p>
      ) : null}
    </section>
  );
}
