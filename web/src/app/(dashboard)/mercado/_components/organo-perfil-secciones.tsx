"use client";

/**
 * Dos secciones del perfil que no son cifras: quién le gana los contratos y
 * cuándo publica.
 */

import dynamic from "next/dynamic";

import type { EstacionalidadEntry } from "@/components/charts/organos-charts";
import { BarraReparto, Muestra } from "@/components/console/dibujos";
import { PanelLoading, SectionTitle } from "@/components/console/panel";
import { SERIE_RESTO } from "@/lib/chart-colors";
import { formatCurrency, formatNumber, formatPercent } from "@/lib/utils";

import type { Adjudicatario } from "../_hooks/use-organos-view";

const OrganosEstacionalidadChart = dynamic(
  () => import("@/components/charts/organos-charts").then((m) => ({ default: m.OrganosEstacionalidadChart })),
  { ssr: false, loading: () => <PanelLoading height={ALTO_MESES} /> },
);

const ALTO_MESES = 150;

/** Cuántos adjudicatarios llevan nombre en la barra; el resto se agrupa. */
const ADJUDICATARIOS_CON_NOMBRE = 5;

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
