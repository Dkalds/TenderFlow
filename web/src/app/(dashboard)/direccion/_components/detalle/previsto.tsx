"use client";

/**
 * ¿Te fías del previsto? La probabilidad que se cuenta en cada etapa, frente a
 * la parte que se gana de verdad, y en qué acabaría el año con cada una.
 *
 * La observada llega del backend con su mínimo (`services/direccion_prevision.py`)
 * y **no se aplica sola**: cambia el previsto de todo el equipo, así que lo
 * decide una persona. Las etapas sin base se quedan como están.
 */
import * as React from "react";
import Link from "next/link";

import { enlaceTablero } from "@/app/(dashboard)/oportunidades/_lib/filtros-tablero";
import { Button } from "@/components/ui/button";
import { useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import type { Schemas } from "@/lib/api-types";
import { medidas } from "@/lib/medidas";
import { etiquetaEtapa } from "@/lib/pipeline-ponderado";
import { cn, formatNumber } from "@/lib/utils";
import { dinero } from "../../_lib/cumbre";
import { BOTON_TINTA, ENLACE_CAPA, Muestra } from "./capa";
import { MesAMes } from "./mes-a-mes";

type Cuadro = Schemas["CuadroDireccion"];
type Etapa = Schemas["ProbabilidadEtapa"];

const pct = (parte: number, total: number) => `${(parte / total) * 100}%`;

/** Ancho en móvil, alto en escritorio: la misma parte en las dos direcciones. */
const RELLENO = "absolute bottom-0 left-0 h-full w-(--parte) md:h-(--parte) md:w-full";

function BarraEtapa({ etapa, mayor }: { etapa: Etapa; mayor: number }) {
  const { observada, usada, n, n_minimo } = etapa;
  const faltan = n_minimo - n;
  return (
    <li className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline md:block">
      <span aria-hidden="true" className="relative order-last col-span-2 block h-5 md:h-59">
        <span className={cn(RELLENO, "bg-foreground/12")} ref={medidas({ "--parte": pct(usada, mayor) })} />
        {observada != null ? (
          <span
            className={cn(RELLENO, "bg-primary md:rounded-t-sm")}
            ref={medidas({ "--parte": pct(observada, mayor) })}
          />
        ) : null}
        <span
          className="bg-foreground ring-estrato-1 absolute inset-y-0 left-[calc(var(--parte)-4px)] w-1 ring-2 md:inset-x-0 md:top-auto md:bottom-[calc(var(--parte)-4px)] md:h-1 md:w-full"
          ref={medidas({ "--parte": pct(usada, mayor) })}
        />
      </span>
      <strong className="font-display text-tf-title md:text-tf-display tf-tnum order-2 font-semibold md:mt-2 md:block">
        {observada != null ? (
          `${observada} %`
        ) : (
          <span className="text-tf-body font-sans font-medium">
            {faltan === 1 ? "Falta 1 cierre" : `Faltan ${formatNumber(faltan)} cierres`}
          </span>
        )}
      </strong>
      <span className="order-1">
        <span className="font-semibold md:block">{etiquetaEtapa(etapa.etapa)}</span>{" "}
        <span className="text-tf-body tf-tnum">Cuentas un {usada} %</span>
      </span>
    </li>
  );
}

function FinDeAnio({ cumbre, objetivo }: { cumbre: Schemas["CumbreAnual"]; objetivo: Schemas["ObjetivoAnual"] }) {
  const meta = objetivo.objetivo_eur ?? null;
  const { fin_previsto_eur: previsto, fin_historico_eur: historico } = cumbre;
  const mayor = Math.max(meta ?? 0, previsto, historico ?? 0, 1);
  const columna = (titulo: string, valor: number, entera: boolean) => (
    <li className="flex-1">
      <span className="relative block h-54" aria-hidden="true">
        {entera ? null : (
          <span
            className="bg-foreground/12 border-foreground absolute inset-x-0 bottom-0 border-t-4"
            ref={medidas({ height: pct(valor, mayor) })}
          />
        )}
        <span
          className="bg-primary absolute inset-x-0 bottom-0 rounded-t-sm"
          ref={medidas({ height: pct(entera ? valor : Math.min(objetivo.ganado_eur, valor), mayor) })}
        />
      </span>
      <strong className="font-display text-tf-title tf-tnum mt-2 block font-semibold whitespace-nowrap">
        {dinero(valor)}
      </strong>
      <span className="font-semibold">{titulo}</span>
    </li>
  );
  return (
    <div className="max-w-md">
      <h3 className="text-tf-body mb-3 font-semibold">Cómo acabaría {objetivo.anio}</h3>
      <div className="relative pt-6">
        {meta != null ? (
          <div className="absolute inset-x-0 top-6 z-10 h-54">
            <p
              className="border-foreground text-tf-body absolute inset-x-0 border-b-2 pb-0.5 text-right font-semibold"
              ref={medidas({ bottom: pct(meta, mayor) })}
            >
              Objetivo, {dinero(meta)}
            </p>
          </div>
        ) : null}
        <ul className="text-tf-body flex gap-3">
          {columna("Lo que cuentas", previsto, false)}
          {historico != null ? columna("Si ganas como siempre", historico, true) : null}
        </ul>
      </div>
    </div>
  );
}

export function PrevistoLateral({ cuadro }: { cuadro: Cuadro }) {
  const guardar = useUpdateOrganizationSettings(cuadro.organization_id);
  const [previas, setPrevias] = React.useState<Record<string, number> | null>(null);
  const distintas = (cuadro.probabilidades_etapa ?? []).filter(
    (etapa) => etapa.observada != null && etapa.observada !== etapa.usada,
  );

  const aplicar = (probabilidades: Record<string, number>, alAcabar: () => void) =>
    guardar.mutate(
      (guardados) => ({ probabilidades_etapa: { ...guardados.probabilidades_etapa, ...probabilidades } }),
      // El fallo lo avisa el global de mutaciones, con el `meta.errorTitle` del hook.
      { onSuccess: alAcabar },
    );
  const usarHistorico = () =>
    aplicar(Object.fromEntries(distintas.map((etapa) => [etapa.etapa, etapa.observada ?? etapa.usada])), () =>
      setPrevias(Object.fromEntries(distintas.map((etapa) => [etapa.etapa, etapa.usada]))),
    );

  return (
    <>
      <Muestra className="bg-primary h-4 w-5.5 rounded-sm">Lo que ganas de verdad</Muestra>
      <Muestra className="bg-foreground h-1 w-5.5">Lo que cuentas hoy</Muestra>
      {previas || distintas.length > 0 ? (
        <Button
          size="lg"
          className={cn("mt-2", BOTON_TINTA)}
          disabled={guardar.isPending}
          onClick={previas ? () => aplicar(previas, () => setPrevias(null)) : usarHistorico}
        >
          {guardar.isPending ? "Guardando…" : previas ? "Deshacer" : "Usar tu histórico"}
        </Button>
      ) : null}
      <p role="status" className="text-tf-body">
        {previas
          ? "El previsto ya ha cambiado para todo el equipo."
          : distintas.length > 0
            ? "Cambia el previsto de todo el equipo."
            : null}
      </p>
      <Link href="/equipo?tab=metodo#probabilidades" className={ENLACE_CAPA}>
        Cambiarlas a mano
      </Link>
      {cuadro.pipeline_sin_importe > 0 ? (
        <Link href={enlaceTablero({ importe: "sin_importe" })} className={ENLACE_CAPA}>
          {cuadro.pipeline_sin_importe === 1
            ? "1 abierta sin importe no suma"
            : `${formatNumber(cuadro.pipeline_sin_importe)} abiertas sin importe no suman`}
        </Link>
      ) : null}
    </>
  );
}

export function Previsto({ cuadro }: { cuadro: Cuadro }) {
  const etapas = cuadro.probabilidades_etapa ?? [];
  const mayor = Math.max(...etapas.flatMap((etapa) => [etapa.usada, etapa.observada ?? 0]), 1);
  return (
    <>
      <div className="grid gap-x-14 gap-y-7 xl:grid-cols-[minmax(0,2.1fr)_minmax(0,1fr)]">
        <div>
          <h3 id="detalle-etapas" className="text-tf-body mb-3 font-semibold">
            De cada 100 que pasan por la etapa, cuántas ganas
          </h3>
          <ul
            aria-labelledby="detalle-etapas"
            className="text-tf-body grid gap-x-1 gap-y-3 md:auto-cols-fr md:grid-flow-col"
          >
            {etapas.map((etapa) => (
              <BarraEtapa key={etapa.etapa} etapa={etapa} mayor={mayor} />
            ))}
          </ul>
        </div>
        {cuadro.cumbre && cuadro.objetivo ? <FinDeAnio cumbre={cuadro.cumbre} objetivo={cuadro.objetivo} /> : null}
      </div>
      <MesAMes cuadro={cuadro} />
    </>
  );
}
