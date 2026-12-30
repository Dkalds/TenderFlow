"use client";

/**
 * El análisis de Mercado › Órganos, órgano a órgano, dentro de la ficha.
 *
 * F1.5 pedía en la ficha el lead-time medio «ya calculado» y la estacionalidad:
 * los calcula el detalle de órgano de Mercado (`GET /analytics/organos/{organo}`)
 * y aquí se pide exactamente ese, con la misma clave de caché que usa Mercado,
 * en vez de sumar en el cliente las cifras de varios órganos —que sería
 * fabricar un agregado que la API no dio (ADR-014)—. Por eso va de uno en
 * uno, con un selector cuando la cuenta tiene varios.
 */

import * as React from "react";
import dynamic from "next/dynamic";

import {
  EnlaceIr,
  Panel,
  PanelEmpty,
  PanelError,
  PanelTitle,
  SectionTitle,
  StatCell,
  StatStrip,
} from "@/components/console/panel";
import { SenalesOrgano } from "@/components/senales-organo";
import { Skeleton } from "@/components/ui/skeleton";
import { useFilteredQuery } from "@/hooks/use-filtered-query";
import { urlApi } from "@/lib/api-client";
import type { CuentaOrgano } from "@/hooks/use-cuentas";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { EMPTY, formatCurrency, formatNumber, formatPercent } from "@/lib/utils";

const OrganosAdjudicatariosChart = dynamic(
  () => import("@/components/charts/organos-charts").then((m) => ({ default: m.OrganosAdjudicatariosChart })),
  { ssr: false, loading: () => <Skeleton className="h-[280px] w-full rounded-md" /> },
);
const OrganosEstacionalidadChart = dynamic(
  () => import("@/components/charts/organos-charts").then((m) => ({ default: m.OrganosEstacionalidadChart })),
  { ssr: false, loading: () => <Skeleton className="h-[200px] w-full rounded-md" /> },
);

export function AnalisisOrgano({
  organos,
  children,
}: {
  organos: readonly CuentaOrgano[];
  /** Lo que la ficha pone entre las cifras, que abren la página, y los gráficos. */
  children: React.ReactNode;
}) {
  const [elegido, setElegido] = React.useState(organos[0]?.organo_nombre ?? "");
  const id = React.useId();
  // Si el órgano elegido deja de ser de la cuenta, se vuelve al primero.
  const organo = organos.some((o) => o.organo_nombre === elegido) ? elegido : (organos[0]?.organo_nombre ?? "");

  const { data, isLoading, error, refetch } = useFilteredQuery(
    ["analytics", "organo-detail", organo],
    urlApi("/api/v1/analytics/organos/{organo}", { organo }),
    { enabled: Boolean(organo), staleTime: 5 * 60 * 1000, meta: META_ERROR_EN_LINEA },
    undefined,
    true,
  );
  const kpis = data?.kpis;
  const sinHistorico = !isLoading && (!kpis || kpis.total_licitaciones === 0);

  return (
    <div className="space-y-6">
      <section aria-labelledby={`${id}-titulo`}>
        <div className="mb-3 flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
          <div className="min-w-0">
            {/* Con varios, el nombre va en el título: son cifras de uno, no de la cuenta. */}
            <h2 id={`${id}-titulo`} className="font-display text-tf-lede font-semibold text-pretty">
              {organos.length > 1 ? `Histórico de ${organo}` : "Histórico del órgano"}
            </h2>
            <p className="text-tf-meta text-muted-foreground mt-0.5">
              Las cifras de Mercado › Órganos, sin filtros de ámbito.
              {organos.length > 1 && " No se suman entre órganos: cada uno se mide sobre su propio histórico."}
            </p>
          </div>
          <div className="flex min-w-0 flex-wrap items-center gap-x-4 gap-y-2">
            {organos.length > 1 && (
              <select
                aria-label="Órgano"
                value={organo}
                onChange={(event) => setElegido(event.target.value)}
                className="border-input bg-card text-tf-body h-8 max-w-full min-w-0 rounded-md border px-2 md:max-w-80"
              >
                {organos.map((o) => (
                  <option key={o.id} value={o.organo_nombre}>
                    {o.organo_nombre}
                  </option>
                ))}
              </select>
            )}
            {organo && (
              <EnlaceIr href={`/mercado?vista=organos&organo_q=${encodeURIComponent(organo)}`}>
                Abrir en Mercado
              </EnlaceIr>
            )}
          </div>
        </div>

        {error ? (
          <Panel>
            <PanelError
              title="No se pudo cargar el análisis del órgano"
              error={error}
              onRetry={() => void refetch()}
              height={120}
            />
          </Panel>
        ) : sinHistorico ? (
          <Panel>
            <PanelEmpty size="linea" hint="Mercado no tiene histórico de este órgano." />
          </Panel>
        ) : (
          // La tira sale ya con sus rótulos mientras llegan las cifras: el
          // esqueleto tiene la forma del dato y la ficha no salta.
          <StatStrip columns={5}>
            <StatCell
              label="Importe total"
              destacado
              className="col-span-2"
              value={kpis ? formatCurrency(kpis.importe_total) : EMPTY}
              hint={kpis && kpis.importe_medio > 0 ? `Medio: ${formatCurrency(kpis.importe_medio)}` : undefined}
              loading={isLoading}
            />
            <StatCell
              label="Licitaciones"
              value={kpis ? formatNumber(kpis.total_licitaciones) : EMPTY}
              hint="En todo su histórico"
              loading={isLoading}
            />
            <StatCell
              label="Adjudicado"
              value={kpis ? formatPercent(kpis.pct_adjudicado) : EMPTY}
              hint="De sus licitaciones"
              loading={isLoading}
            />
            <StatCell
              label="Días hasta adjudicar"
              // Tras la destacada quedan tres: a dos columnas, esta cierra la fila.
              className="max-lg:col-span-2"
              value={kpis?.lead_time_medio != null ? `${Math.round(kpis.lead_time_medio)} días` : EMPTY}
              // El pie de la celda corta en una línea: a 1024 se perdía el final.
              hint={<span className="whitespace-normal">Mediana, desde la publicación</span>}
              loading={isLoading}
            />
          </StatStrip>
        )}
      </section>

      {children}

      {!error && !sinHistorico && kpis && (
        <Panel>
          <PanelTitle as="h2" title="Cómo contrata" hint={organos.length > 1 ? organo : undefined} />
          <div className="grid gap-x-10 gap-y-6 lg:grid-cols-2">
            {(data?.top_adjudicatarios?.length ?? 0) > 0 && (
              <section>
                <SectionTitle as="h3">Quién gana aquí</SectionTitle>
                <OrganosAdjudicatariosChart data={data?.top_adjudicatarios ?? []} />
              </section>
            )}
            {(data?.estacionalidad?.length ?? 0) > 0 && (
              <section>
                <SectionTitle as="h3">Cuándo publica</SectionTitle>
                <OrganosEstacionalidadChart data={data?.estacionalidad ?? []} />
              </section>
            )}
          </div>
          <div className="border-divider mt-5 border-t pt-4">
            <SenalesOrgano kpis={kpis} />
          </div>
        </Panel>
      )}
    </div>
  );
}
