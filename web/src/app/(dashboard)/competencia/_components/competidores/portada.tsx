"use client";

/**
 * Lo primero que se ve de la competencia: un titular, las cuatro preguntas con su
 * respuesta ya puesta, el mapa pintado con la que esté activa y, al lado, la empresa
 * elegida.
 */

import Link from "next/link";
import { Eye } from "lucide-react";

import { FraseBanda } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatCompactCurrency, formatNumber } from "@/lib/utils";

import { drillDownIds } from "../../_hooks/competidores-tabla";
import type { CompetitorsData, Metrica } from "../../_hooks/competidores-types";
import type { Competencia } from "../../_hooks/use-competencia";
import { esVigilada } from "../../_hooks/vigilados";
import { nombreEmpresa } from "../../_lib/nombre-empresa";
import { type Modo, PREGUNTAS } from "../../_lib/preguntas";
import { ID_MAPA } from "../../_lib/resumen-empresa";
import { leyenda } from "../../_lib/tonos";
import { diaCorto, opcionesDeTramo } from "../../_lib/tramo";
import { Desplegable, Grupo } from "./controles-marco";
import { MapaCompetencia } from "./mapa";
import { MapaCargando, useLienzo } from "./mapa-territorios";
import { ResumenEmpresa } from "./resumen-empresa";

const MEDIDAS: readonly { value: Metrica; label: string }[] = [
  { value: "importe", label: "Importe" },
  { value: "count", label: "Contratos" },
];

export function Portada({
  competencia,
  onPulsarMapa,
}: {
  competencia: Competencia;
  onPulsarMapa: (nombre: string) => void;
}) {
  const { data, dice, modo, metrica, empresas, elegida, rival, tecnologias, clave, tramo } = competencia;
  const vacio = data != null && dice == null;

  return (
    <section
      aria-label="El mapa de tu competencia"
      className="bg-rail flex-none gap-5 xl:grid xl:grid-cols-[minmax(0,1fr)_24.25rem]"
    >
      <div className={cn(MARCO, "min-w-0 px-4 pt-3 pb-5 md:px-6 xl:pr-0")}>
        <div aria-live="polite">
          {data ? (
            <FraseBanda
              primera={dice?.[modo].titular[0] ?? "Nadie ha ganado contratos aquí."}
              segunda={dice?.[modo].titular[1] ?? "Prueba con otro periodo o con menos filtros."}
              espera
            />
          ) : (
            <div className="space-y-2">
              <Skeleton className="h-10 w-96 max-w-full rounded-md" />
              <Skeleton className="h-10 w-80 max-w-full rounded-md" />
            </div>
          )}
        </div>

        <Preguntas competencia={competencia} />

        <div className="mt-3.5 flex flex-wrap items-center gap-2 md:gap-3">
          {tecnologias.opciones.length ? (
            <Grupo
              etiqueta="Tecnología"
              opciones={tecnologias.opciones}
              valor={tecnologias.elegida}
              onCambiar={tecnologias.elegir}
            />
          ) : null}
          {competencia.conImportes ? (
            <Grupo etiqueta="Medir por" opciones={MEDIDAS} valor={metrica} onCambiar={competencia.setMetrica} />
          ) : null}
          {clave ? (
            <Desplegable
              etiqueta="Periodo"
              opciones={opcionesDeTramo()}
              valor={clave}
              onCambiar={competencia.setClave}
            />
          ) : tramo.antes ? (
            // Las fechas del ámbito se cambian en el ámbito.
            <span className="text-tf-body text-rail-muted">{tramo.columnas[0]}</span>
          ) : null}
        </div>

        {vacio ? null : (
          <div
            aria-busy={competencia.desfasado || !data}
            className={cn("transition-opacity duration-150", competencia.desfasado && "opacity-60")}
          >
            {data ? (
              <p className="text-tf-body text-rail-foreground tf-tnum mt-2.5">{resumenDelMercado(data)}</p>
            ) : (
              <Skeleton className="mt-3.5 h-4 w-72 max-w-full rounded-sm" />
            )}
            <div id={ID_MAPA} tabIndex={-1} className="mt-2 outline-none max-md:-mx-2">
              {data ? (
                <MapaCompetencia
                  empresas={empresas}
                  porImporte={competencia.porImporte}
                  metrica={metrica}
                  modo={modo}
                  elegida={elegida?.nombre}
                  rival={rival?.nombre}
                  onPulsar={onPulsarMapa}
                />
              ) : (
                <MapaCargando />
              )}
            </div>
            {data ? (
              <div className="text-tf-meta mt-3 flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
                <Leyenda modo={modo} metrica={metrica} data={data} antes={tramo.antes} />
                <Vigilas competencia={competencia} onPulsar={onPulsarMapa} />
              </div>
            ) : null}
          </div>
        )}
      </div>
      {vacio ? null : (
        <div className="px-3 pb-5 md:px-6 xl:pl-0">
          <ResumenEmpresa competencia={competencia} />
        </div>
      )}
    </section>
  );
}

function resumenDelMercado(data: CompetitorsData): string {
  const n = data.total_empresas;
  const cifras = [
    n === 1 ? "1 empresa" : `${formatNumber(n)} empresas`,
    `${formatNumber(data.total_adjudicaciones)} ${data.total_adjudicaciones === 1 ? "contrato" : "contratos"}`,
    data.importe_total ? formatCompactCurrency(data.importe_total) : "sin importes publicados",
  ].join(" · ");
  return data.truncado && data.primera_fecha
    ? `${cifras}, los más recientes desde el ${diaCorto(data.primera_fecha)}`
    : cifras;
}

function Preguntas({ competencia: { dice, data, modo, setModo } }: { competencia: Competencia }) {
  if (data && !dice) return null;
  return (
    <div
      role="group"
      aria-label="Qué quieres ver en el mapa"
      className="mt-4 grid grid-cols-2 gap-2 min-[84rem]:grid-cols-4"
    >
      {PREGUNTAS.map(({ modo: clave, texto }) => {
        const activa = clave === modo;
        const respuesta = dice?.[clave].corta;
        return (
          <button
            key={clave}
            type="button"
            aria-pressed={activa}
            onClick={() => setModo(clave)}
            className={cn(
              "text-tf-body flex min-w-0 cursor-pointer flex-col rounded-md border px-3 py-2 text-left text-balance transition-colors",
              activa
                ? "border-rail-foreground bg-rail-foreground text-rail"
                : "border-rail-line bg-rail-hover hover:border-rail-muted",
            )}
          >
            <span className={cn("text-tf-meta block", activa ? "text-rail/80" : "text-rail-muted")}>{texto}</span>
            {respuesta ? (
              <>
                <span className="tf-tnum block font-semibold">{respuesta[0]}</span>
                <span className={cn("tf-tnum block", activa ? "text-rail/85" : "text-rail-foreground")}>
                  {respuesta[1]}
                </span>
              </>
            ) : (
              <span className="block space-y-1.5 py-1">
                <Skeleton className="h-3.5 w-32 max-w-full" />
                <Skeleton className="h-3.5 w-24 max-w-full" />
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

function Leyenda({
  modo,
  metrica,
  data,
  antes,
}: {
  modo: Modo;
  metrica: Metrica;
  data: CompetitorsData;
  antes: string | null;
}) {
  const { paises } = useLienzo();
  return (
    <div className="text-rail-foreground flex flex-wrap items-center gap-x-4 gap-y-1.5">
      {leyenda(modo, metrica).map(({ muestra, texto }) => (
        <span key={texto} className="inline-flex items-center gap-1.5">
          <span aria-hidden="true" className={cn("ring-rail-line size-3.5 flex-none rounded-sm ring-1", muestra)} />
          {texto}
        </span>
      ))}
      <span className="text-rail-muted">{pie(modo, data, antes, paises)}</span>
    </div>
  );
}

/** La letra pequeña de cada pregunta: qué se queda fuera o con qué se compara. `paises`: las que caben en tierra. */
function pie(modo: Modo, data: CompetitorsData, antes: string | null, paises: number): string {
  switch (modo) {
    case "manda":
      // No todas tienen isla: el mar se acaba antes que las empresas.
      return (data.competitors?.length ?? 0) <= paises
        ? ""
        : "Las islas son empresas más pequeñas. Están todas en la tabla de abajo.";
    case "reparto": {
      // A cero no hay ningún importe publicado del que sacarlo.
      if (!data.hhi) return "";
      const ahora = `Índice de concentración por importe: ${formatNumber(Math.round(data.hhi))}.`;
      const previo =
        data.anterior?.hhi && antes ? ` ${mayuscula(antes)} era ${formatNumber(Math.round(data.anterior.hhi))}.` : "";
      return ahora + previo;
    }
    case "baja":
      return "Cuánto rebajan el presupuesto, con 5 o más contratos comparables.";
    case "mueve":
      return antes ? `Contratos ganados ${antes} y ahora.` : "";
  }
}

const mayuscula = (texto: string) => texto.charAt(0).toUpperCase() + texto.slice(1);

function Vigilas({
  competencia: { empresas, vigiladas, movimientos },
  onPulsar,
}: {
  competencia: Competencia;
  onPulsar: (nombre: string) => void;
}) {
  const aqui = empresas.filter((e) => esVigilada(e, vigiladas));
  const idsAqui = new Set(aqui.flatMap(drillDownIds));
  const fuera = (movimientos?.empresas ?? []).filter((v) => !idsAqui.has(v.empresa_id));
  if (!vigiladas.size) return null;
  return (
    <div className="text-rail-muted flex flex-wrap items-center gap-1.5">
      <span className="mr-0.5 inline-flex items-center gap-1.5">
        <Eye className="size-4" aria-hidden="true" />
        {aqui.length ? "Vigilas" : "Ninguna de las que vigilas está en el mapa:"}
      </span>
      {aqui.map((e) => (
        <button
          key={e.nombre}
          type="button"
          onClick={() => onPulsar(e.nombre)}
          className="border-rail-line bg-rail-hover text-rail-foreground hover:border-rail-muted h-11 cursor-pointer rounded-md border px-2.5 font-medium transition-colors md:h-7"
        >
          {e.corto}
        </button>
      ))}
      {fuera.length && aqui.length ? <span>Fuera del mapa:</span> : null}
      {fuera.map((v) => (
        <Link
          key={v.empresa_id}
          href={`/competencia/empresa/${v.empresa_id}`}
          className="decoration-rail-muted text-rail-foreground hover:decoration-rail-foreground px-1 py-2 underline underline-offset-4 md:py-0"
        >
          {nombreEmpresa(v.nombre)}
        </Link>
      ))}
    </div>
  );
}
