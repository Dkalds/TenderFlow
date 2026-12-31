"use client";

/**
 * Perfil del órgano abierto, en una franja horizontal bajo el mapa.
 *
 * Vivía en una columna de 420 px a la derecha, que sólo existía a partir de
 * `xl` y sólo tras un clic. Ahora ocupa el ancho entero, arranca abierto con
 * el primero del ranking y el mapa sigue ahí para saltar al siguiente.
 */

import Link from "next/link";
import { startTransition } from "react";
import { X } from "lucide-react";

import {
  EnlaceIr,
  PanelEmpty,
  PanelError,
  StatCell,
  StatStrip,
  SUPERFICIE_PANEL,
  TONO_PANEL,
} from "@/components/console/panel";
import { SeguirBoton } from "@/components/seguir-boton";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useCuentaDeOrgano } from "@/hooks/use-seguir-cuenta";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { useScopedHref } from "@/lib/filters";
import { cn, EMPTY, formatCurrency, formatNumber, formatPercent } from "@/lib/utils";
import { SenalesOrgano } from "@/components/senales-organo";

import { MejorPuntuadas } from "../../organos/ficha/_components/mejor-puntuadas";
import type { OrganoDetailResponse } from "../_hooks/use-organos-view";
import { AdjudicatariosCuota, CuandoPublica } from "./organo-perfil-secciones";

/** Lo que ve un `viewer` en lugar de «Seguir»: de qué cuenta es el órgano. */
function CuentaSoloLectura({ organo }: { organo: string }) {
  const { data: cuenta } = useCuentaDeOrgano(organo);
  if (!cuenta) return null;
  return (
    <Link
      href={`/cuentas/${cuenta.id}`}
      className="border-divider text-tf-micro text-muted-foreground hover:text-foreground max-w-[10rem] flex-none truncate rounded-md border px-1.5 py-0.5 transition-colors"
    >
      Cuenta: {cuenta.nombre}
    </Link>
  );
}

/** Adónde salta la vista al abrir el perfil desde el ranking. */
export const ID_CABECERA_PERFIL = "perfil-organo";

export function OrganoPerfil({
  organo,
  rango,
  ordenTxt,
  ccaa,
  detalle,
  isLoading,
  error,
  onRetry,
  onClose,
}: {
  organo: string;
  /** Posición del órgano en el ranking por la medida activa. */
  rango: number | null;
  ordenTxt: string;
  ccaa?: string | null;
  detalle: OrganoDetailResponse | undefined;
  isLoading: boolean;
  /** El fallo de la consulta del órgano: se dice, no se disfraza de «sin datos». */
  error?: unknown;
  onRetry?: () => void;
  onClose: () => void;
}) {
  const puedeEscribir = usePuedeEscribir();
  const scopedHref = useScopedHref();
  const kpis = detalle?.kpis;
  const subtitulo = [
    rango != null && rango > 0 ? `N.º ${formatNumber(rango)} por ${ordenTxt}` : "Perfil del órgano",
    ccaa ?? null,
  ]
    .filter((pieza): pieza is string => pieza != null)
    .join(" · ");

  return (
    <section aria-label={`Perfil de ${organo}`} className={cn(SUPERFICIE_PANEL, TONO_PANEL.accent, "px-4 py-3.5")}>
      {/* `grid-cols-1`: sin él la columna implícita mide lo que pida su contenido
          y el perfil se salía de la pantalla en el móvil. */}
      <div className="grid grid-cols-1 gap-x-7 gap-y-5 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)_minmax(0,1fr)]">
        <div className="flex min-w-0 flex-col gap-3">
          <div className="flex items-start gap-2">
            <div className="min-w-0 flex-1">
              <h2
                id={ID_CABECERA_PERFIL}
                tabIndex={-1}
                className="font-display text-tf-title leading-tight font-semibold outline-none"
              >
                {organo}
              </h2>
              <p className="text-tf-meta text-muted-foreground mt-1">{subtitulo}</p>
            </div>
            {/* El control único «Seguir», que para un órgano crea o completa la
                cuenta objetivo de la organización activa (`/cuentas`). Un
                `viewer` no puede seguir: ve de qué cuenta es. */}
            {puedeEscribir ? (
              <SeguirBoton
                targetType="organo"
                targetId={organo}
                etiqueta={`el órgano ${organo}`}
                variante="icono"
                className="flex-none"
              />
            ) : (
              <CuentaSoloLectura organo={organo} />
            )}
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Cerrar perfil del órgano"
              onClick={() => startTransition(onClose)}
              className="flex-none"
            >
              <X aria-hidden="true" />
            </Button>
          </div>

          {isLoading ? (
            <Skeleton className="h-36 w-full" />
          ) : kpis ? (
            <>
              <StatStrip columns={2} sinMarco>
                <StatCell label="Licitaciones" value={formatNumber(kpis.total_licitaciones)} />
                <StatCell
                  label="Importe total"
                  value={formatCurrency(kpis.importe_total)}
                  hint={kpis.importe_medio > 0 ? `Medio: ${formatCurrency(kpis.importe_medio)}` : undefined}
                />
                <StatCell
                  label="Adjudicado"
                  value={formatPercent(kpis.pct_adjudicado)}
                  hint="De las licitaciones del órgano"
                />
                <StatCell
                  label="Días hasta adjudicar"
                  value={kpis.lead_time_medio != null ? `${Math.round(kpis.lead_time_medio)} días` : EMPTY}
                  hint="Mediana, de la publicación a la adjudicación"
                />
              </StatStrip>
              <SenalesOrgano kpis={kpis} />
              <div className="mt-auto flex flex-wrap gap-x-4 gap-y-1">
                <EnlaceIr href={scopedHref(`/detalle?q=${encodeURIComponent(organo)}`)}>
                  Ver sus {formatNumber(kpis.total_licitaciones)} licitaciones
                </EnlaceIr>
              </div>
            </>
          ) : null}
        </div>

        {isLoading ? (
          <>
            <Skeleton className="h-44 w-full" />
            <Skeleton className="h-44 w-full" />
          </>
        ) : error ? (
          <div className="xl:col-span-2">
            <PanelError variant="inline" title="No se pudo cargar el órgano" error={error} onRetry={onRetry} />
          </div>
        ) : detalle && kpis ? (
          <>
            <AdjudicatariosCuota adjudicatarios={detalle.top_adjudicatarios ?? []} />
            <div className="flex min-w-0 flex-col gap-4">
              {detalle.estacionalidad?.length ? <CuandoPublica estacionalidad={detalle.estacionalidad} /> : null}
              {detalle.top_scored?.length || detalle.ranking_truncado ? (
                <MejorPuntuadas
                  items={detalle.top_scored ?? []}
                  truncado={detalle.ranking_truncado}
                  corte={detalle.ranking_corte}
                />
              ) : null}
            </div>
          </>
        ) : (
          <div className="xl:col-span-2">
            <PanelEmpty
              size="sm"
              title="Sin datos del órgano"
              hint="Este órgano no tiene licitaciones en el ámbito actual."
            />
          </div>
        )}
      </div>
    </section>
  );
}
