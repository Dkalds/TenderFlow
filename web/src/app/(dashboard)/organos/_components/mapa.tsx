"use client";

import dynamic from "next/dynamic";

import { ALTO_MAPA } from "@/components/charts/alturas";
import type { PuntoMapaOrgano } from "@/components/charts/organos-charts";
import { Panel, PanelEmpty, PanelLoading, PanelTitle } from "@/components/console/panel";
import type { OrganoFila } from "@/hooks/use-organos";
import { SERIE_PRINCIPAL, SERIE_RESTO } from "@/lib/chart-colors";
import { mediana } from "@/lib/chart-interaction";
import { formatCompactCurrency, formatNumber, truncate } from "@/lib/utils";

const OrganosMapaChart = dynamic(
  () => import("@/components/charts/organos-charts").then((m) => ({ default: m.OrganosMapaChart })),
  { ssr: false, loading: () => <PanelLoading height={ALTO_MAPA} /> },
);

/** Cuántos llevan su nombre al lado, además del elegido y de los que sigue el equipo. */
const CON_NOMBRE = 3;

function Punto({ color, opacidad = 1 }: { color: string; opacidad?: number }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 10 10" className="size-2.5">
      <circle cx="5" cy="5" r="4.5" fill={color} fillOpacity={opacidad} />
    </svg>
  );
}

/** Los que más publican, cada uno donde le ponen sus licitaciones y su importe. */
export function Mapa({
  titulo,
  organos,
  sinImporte,
  elegido,
  sigue,
  onElegir,
}: {
  titulo: string;
  /** Con licitaciones y con importe: los ejes son logarítmicos y no tienen cero. */
  organos: readonly OrganoFila[];
  sinImporte: number;
  elegido: OrganoFila | undefined;
  sigue: (organo: OrganoFila) => boolean;
  onElegir: (organo: string) => void;
}) {
  const puntos = organos.map((organo, i): PuntoMapaOrgano => {
    const seguido = sigue(organo);
    const seleccionado = organo === elegido;
    return {
      organo: organo.organo,
      count: organo.licitaciones,
      importe: organo.importe ?? 0,
      etiqueta: i < CON_NOMBRE || seguido || seleccionado ? truncate(organo.organo, 28) : "",
      seguido,
      seleccionado,
    };
  });
  const medianaCount = mediana(puntos.map(({ count }) => count));
  const medianaImporte = mediana(puntos.map(({ importe }) => importe));
  // Con las mismas cifras caen en el mismo sitio, y solo se ve y se pulsa el de encima.
  const tapados = puntos.length - new Set(puntos.map(({ count, importe }) => `${count} ${importe}`)).size;

  return (
    <section aria-labelledby="mapa-organos" className="min-w-0">
      <Panel className="h-full">
        <PanelTitle as="h2" id="mapa-organos" title={titulo} className="mb-0" />
        <p className="text-tf-meta text-muted-foreground mb-2">
          Más a la derecha, más licitaciones; más arriba, más importe. Pulsa un punto.
        </p>
        {puntos.length === 0 ? (
          <PanelEmpty
            title="Ninguno tiene importe publicado"
            hint="Sin importe no hay dónde ponerlos. En Todos están con sus licitaciones."
          />
        ) : (
          <>
            <OrganosMapaChart
              puntos={puntos}
              medianaCount={medianaCount}
              medianaImporte={medianaImporte}
              onOrganoClick={onElegir}
            />
            <ul className="text-tf-meta text-muted-foreground mt-2.5 flex flex-wrap gap-x-5 gap-y-1">
              {puntos.some(({ seguido }) => seguido) && (
                <li className="inline-flex items-center gap-1.5">
                  <Punto color={SERIE_PRINCIPAL} />
                  Los que sigues
                </li>
              )}
              <li className="inline-flex items-center gap-1.5">
                <Punto color={SERIE_RESTO} opacidad={0.6} />
                El resto
              </li>
              {medianaCount != null && medianaImporte != null && (
                <li>
                  Líneas de puntos: la mediana de los que se ven, {formatNumber(Math.round(medianaCount))}{" "}
                  {Math.round(medianaCount) === 1 ? "licitación" : "licitaciones"} y{" "}
                  {formatCompactCurrency(medianaImporte)}
                </li>
              )}
              {tapados > 0 && (
                <li>
                  {tapados === 1
                    ? "1 órgano queda debajo de otro con las mismas cifras: se llega con Anterior y Siguiente"
                    : `${formatNumber(tapados)} órganos quedan debajo de otros con las mismas cifras: se llega con Anterior y Siguiente`}
                </li>
              )}
              {sinImporte > 0 && (
                <li>
                  {sinImporte === 1
                    ? "1 órgano sin importe publicado no sale en el mapa"
                    : `${formatNumber(sinImporte)} órganos sin importe publicado no salen en el mapa`}
                </li>
              )}
            </ul>
          </>
        )}
      </Panel>
    </section>
  );
}
