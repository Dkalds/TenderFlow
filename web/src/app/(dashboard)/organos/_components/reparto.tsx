"use client";

import * as React from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight } from "lucide-react";

import { ALTO_MAPA } from "@/components/charts/alturas";
import {
  Panel,
  PanelEmpty,
  PanelError,
  PanelLoading,
  Segmented,
  StatCell,
  StatStrip,
  SUPERFICIE_PANEL,
} from "@/components/console/panel";
import { BotonSeguirOrgano } from "@/components/organos/boton-seguir-organo";
import { Button } from "@/components/ui/button";
import { useHidratado } from "@/hooks/use-hidratado";
import { useMediaQuery } from "@/hooks/use-media-query";
import { useOrganos, useOrganosSeguidos, useRepartoOrganos, type OrganoFila } from "@/hooks/use-organos";
import { hrefFichaOrgano } from "@/lib/organos";
import { cn, formatCompactCurrency, formatNumber, formatPercent } from "@/lib/utils";

import { FECHAS_ESTIMADAS, SIN_AGREGADAS } from "../_lib/meses";
import { Concentracion } from "./concentracion";
import { Mapa } from "./mapa";

type Medida = "licitaciones" | "importe";

const MEDIDAS = [
  { value: "licitaciones", label: "Licitaciones" },
  { value: "importe", label: "Importe" },
] as const;
const DE_QUE = { licitaciones: "de las licitaciones", importe: "del importe" };

/** Con diez o menos, los diez primeros son todos: no hay reparto que contar. */
function titularDe(medida: Medida, organos: number, pct: number | null): string {
  if (organos === 1) return "Solo publica 1 órgano con estos filtros.";
  if (organos <= 10) return `Solo publican ${formatNumber(organos)} órganos con estos filtros.`;
  if (pct === null) return "Ningún órgano ha publicado importes con estos filtros.";
  return medida === "licitaciones"
    ? `Los 10 órganos que más publican reúnen el ${formatPercent(pct, 0)} de las licitaciones.`
    : `Los 10 órganos con más importe reúnen el ${formatPercent(pct, 0)} del importe publicado.`;
}

/** El punto elegido. «Anterior» y «Siguiente» recorren el mapa sin ratón. */
function Elegido({
  organos,
  elegido,
  onElegir,
}: {
  organos: readonly OrganoFila[];
  elegido: OrganoFila;
  onElegir: (organo: string) => void;
}) {
  const indice = organos.indexOf(elegido);
  const paso = (nombre: string, destino: OrganoFila | undefined, Icono: typeof ChevronLeft) => (
    <Button
      variant="ghost"
      size="icon-sm"
      className="diana-tactil"
      aria-label={nombre}
      disabled={!destino}
      onClick={() => destino && onElegir(destino.organo)}
    >
      <Icono aria-hidden="true" />
    </Button>
  );
  return (
    <section aria-label="Órgano elegido">
      <Panel className="space-y-3">
        <div aria-live="polite" className="space-y-3">
          <div>
            <Link
              href={hrefFichaOrgano(elegido.organo)}
              className="diana-tactil text-tf-lede hover:text-primary line-clamp-3 font-semibold hover:underline"
            >
              {elegido.organo}
            </Link>
            {elegido.ccaa && <p className="text-tf-meta text-muted-foreground">{elegido.ccaa}</p>}
          </div>
          <StatStrip columns={2} sinMarco className="border-divider border-y">
            <StatCell label="Licitaciones" value={formatNumber(elegido.licitaciones)} />
            <StatCell label="Importe" value={formatCompactCurrency(elegido.importe)} />
            <StatCell label="Abiertas" value={formatNumber(elegido.abiertas)} />
            <StatCell label="Vencen en 12 meses" value={formatNumber(elegido.vencen)} />
          </StatStrip>
          <p className="text-tf-meta text-muted-foreground text-pretty">{FECHAS_ESTIMADAS}</p>
        </div>
        <div className="flex items-center justify-between">
          <BotonSeguirOrgano organo={elegido.organo} organoNorm={elegido.organo_norm} alcance="organo" />
          <span className="flex">
            {paso("Anterior", organos[indice - 1], ChevronLeft)}
            {paso("Siguiente", organos[indice + 1], ChevronRight)}
          </span>
        </div>
      </Panel>
    </section>
  );
}

/** Cómo se reparte lo que se publica: cuánto reúnen los diez primeros y dónde cae cada uno. */
export default function Reparto() {
  const [medida, setMedida] = React.useState<Medida>("licitaciones");
  const [pulsado, setPulsado] = React.useState<string>();
  // El plano no se lee en un móvil: ahí van el titular y la rejilla.
  const conMapa = useMediaQuery("(min-width: 48rem)");
  const reparto = useRepartoOrganos();
  const lista = useOrganos({ orden: "licitaciones", desc: true });
  const seguidos = useOrganosSeguidos().data;

  // La página pide el mismo reparto para su pestaña y se hidrata antes que esta vista.
  const hidratado = useHidratado();

  // Un cero de los filtros anteriores no dice nada de estos.
  const sinSaber = reparto.isPending || (reparto.isPlaceholderData && reparto.data?.organos === 0);
  if (!hidratado || sinSaber) return <PanelLoading height={480} className="rounded-xl" />;
  if (!reparto.data) {
    return (
      <PanelError title="No se pudo cargar el reparto" error={reparto.error} onRetry={() => void reparto.refetch()} />
    );
  }

  const { organos: cuantos } = reparto.data;
  if (cuantos === 0) {
    return (
      <div className={SUPERFICIE_PANEL}>
        <PanelEmpty
          size="pagina"
          title="Ningún órgano publica con estos filtros"
          hint="Amplía las fechas o quita alguno de los filtros de arriba."
        />
      </div>
    );
  }
  const exacto = medida === "licitaciones" ? reparto.data.top10_licitaciones : reparto.data.top10_importe;
  const pct = exacto === null ? null : Math.round(exacto);
  const titular = titularDe(medida, cuantos, pct);

  const primeros = lista.data?.pages[0];
  const items = primeros?.items ?? [];
  const dibujados = items.filter(({ licitaciones, importe }) => licitaciones > 0 && (importe ?? 0) > 0);
  const elegido = dibujados.find(({ organo }) => organo === pulsado) ?? dibujados[0];
  const quedan = (primeros?.total ?? 0) > items.length;
  // Llegan por separado: hasta que están las dos, el titular y el mapa pueden ser de filtros distintos.
  const deAntes = reparto.isPlaceholderData || lista.isPlaceholderData;

  return (
    <div aria-busy={deAntes || undefined} className={cn("space-y-4 transition-opacity", deAntes && "opacity-60")}>
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="max-w-[45rem] space-y-1">
          <p aria-live="polite" className="font-display text-tf-title font-semibold text-pretty">
            {titular}
          </p>
          <p className="text-tf-meta text-muted-foreground">{SIN_AGREGADAS}</p>
        </div>
        <Segmented value={medida} onChange={setMedida} options={MEDIDAS} aria-label="Medida" />
      </div>
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_360px] xl:items-stretch">
        {conMapa &&
          (lista.isPending ? (
            <PanelLoading height={ALTO_MAPA} className="rounded-xl" />
          ) : lista.isError ? (
            <PanelError title="No se pudo cargar el mapa" error={lista.error} onRetry={() => void lista.refetch()} />
          ) : (
            <Mapa
              titulo={quedan ? `Los ${formatNumber(items.length)} que más publican` : "Todos los que publican"}
              organos={dibujados}
              sinImporte={items.length - dibujados.length}
              elegido={elegido}
              sigue={({ organo_norm }) => seguidos?.has(organo_norm) ?? false}
              onElegir={setPulsado}
            />
          ))}
        <div className="grid items-start gap-4 md:grid-cols-2 xl:grid-cols-1 xl:content-start">
          {conMapa && elegido && <Elegido organos={dibujados} elegido={elegido} onElegir={setPulsado} />}
          {pct !== null && cuantos > 10 && (
            <Concentracion pct={pct} organos={cuantos} deQue={DE_QUE[medida]} titular={titular} />
          )}
        </div>
      </div>
    </div>
  );
}
