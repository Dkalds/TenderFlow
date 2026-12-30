"use client";

/**
 * Las tres secciones del perfil que no son cifras: quién le gana los contratos,
 * cuándo publica y sus licitaciones mejor puntuadas.
 */

import dynamic from "next/dynamic";

import { CotaScore } from "@/components/console/chip-banda";
import { PanelLoading, SectionTitle } from "@/components/console/panel";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { Pista } from "@/components/ui/pista";
import { SERIE_PRINCIPAL, SERIE_RESTO } from "@/lib/chart-colors";
import { urlHttp } from "@/lib/url-http";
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
      tinta: { fill: SERIE_PRINCIPAL, fillOpacity: 1 - i * 0.18 },
    })),
    ...(resto.length > 0
      ? [
          {
            nombre: `Otros ${formatNumber(resto.length)} adjudicatarios`,
            importe: restoImporte,
            tinta: { fill: SERIE_RESTO },
          },
        ]
      : []),
  ].map((t) => ({ ...t, pct: total > 0 ? (t.importe / total) * 100 : 0 }));

  let x = 0;
  return (
    <section>
      <SectionTitle as="h3" hint={`entre sus ${formatNumber(adjudicatarios.length)} primeros adjudicatarios`}>
        Quién le gana los contratos
      </SectionTitle>
      {total > 0 ? (
        <>
          <svg
            role="img"
            aria-label={tramos.map((t) => `${t.nombre}: ${formatPercent(t.pct, 0)}`).join(", ")}
            className="h-5 w-full rounded-md"
            viewBox="0 0 100 8"
            preserveAspectRatio="none"
          >
            {tramos.map((t) => {
              const inicio = x;
              x += t.pct;
              return <rect key={t.nombre} x={inicio} y="0" width={Math.max(0, t.pct - 0.4)} height="8" {...t.tinta} />;
            })}
          </svg>
          <ol className="mt-2 space-y-1">
            {tramos.map((t) => (
              <li key={t.nombre} className="text-tf-meta flex items-center gap-2">
                <svg aria-hidden="true" className="h-2.5 w-2.5 flex-none" viewBox="0 0 10 10">
                  <rect width="10" height="10" rx="2" {...t.tinta} />
                </svg>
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

export function CuandoPublica({ estacionalidad }: { estacionalidad: { mes_numero: number; count: number }[] }) {
  return (
    <section>
      <SectionTitle as="h3" hint="licitaciones por mes del año">
        Cuándo publica
      </SectionTitle>
      <OrganosEstacionalidadChart data={estacionalidad} height={ALTO_MESES} />
    </section>
  );
}

/**
 * Las mejor puntuadas, una línea cada una. El color de la cota sale de la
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
        hint={items.length ? `${formatNumber(visibles.length)} de ${formatNumber(items.length)}` : undefined}
      >
        Mejor puntuadas
      </SectionTitle>
      {items.length ? null : (
        <p className="text-tf-meta text-muted-foreground">Ninguna puntuada en el tramo que entra en el ranking.</p>
      )}
      <ul className="space-y-1.5" hidden={!items.length}>
        {visibles.map((s) => {
          const titulo = s.titulo ?? s.id_externo;
          const enlace = urlHttp(s.url);
          return (
            <li key={s.id_externo} className="text-tf-meta flex items-center gap-2">
              <span className="flex-none">
                <span className="sr-only">Puntuación, banda {s.banda ?? "sin puntuar"}: </span>
                <CotaScore score={s.score} banda={s.banda} />
              </span>
              <Pista contenido={titulo}>
                {enlace ? (
                  <a
                    href={enlace}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-primary min-w-0 flex-1 truncate font-medium hover:underline"
                  >
                    {titulo}
                    <AvisoPestanaNueva />
                  </a>
                ) : (
                  <span className="min-w-0 flex-1 truncate font-medium">{titulo}</span>
                )}
              </Pista>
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
