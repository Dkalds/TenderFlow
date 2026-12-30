"use client";

import Link from "next/link";
import {
  claseChip,
  claseDeIcono,
  FORMA_CHIP_PLAZO,
  claveDe,
  destinoDe,
  esFechaCalculada,
  etiquetaKind,
  ICONOS,
} from "@/app/(dashboard)/mi-pipeline/_components/agenda/agenda-meta";
import {
  origenDelHito,
  plazoChip,
  tipoDeFecha,
  tituloDe,
} from "@/app/(dashboard)/mi-pipeline/_components/agenda/agenda-texto";
import { cn, formatCompactCurrency, formatNumber } from "@/lib/utils";
import { ROTULO_DATO } from "@/components/console/panel";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import type { DiaSemana, TonoCarril, TramoSemana } from "./tu-dia-semana-data";

/** Bloques apilados por día antes de pasar a texto: los que caben en el alto de la tira. */
const TOPE_BLOQUES_DIA = 4;

/**
 * El perfil de la semana: una columna por día con un bloque apilado por
 * compromiso, así que un viernes cargado se ve más alto antes de leer nada. El
 * recuento va escrito para el lector de pantalla.
 */
export function TiraDeDias({ dias, etiquetadaPor }: { dias: DiaSemana[]; etiquetadaPor: string }) {
  return (
    <ol aria-labelledby={etiquetadaPor} className="grid grid-cols-8 gap-1 sm:gap-2">
      {dias.map((dia) => {
        const visibles = Math.min(dia.n, TOPE_BLOQUES_DIA);
        return (
          <li
            key={dia.clave}
            className={cn(
              "flex min-w-0 flex-col items-center rounded-md px-1 pt-2 pb-1.5 sm:px-2",
              dia.hoy ? "bg-accent" : dia.findeSemana && "bg-muted/40",
            )}
          >
            <span className={cn(ROTULO_DATO, dia.hoy && "text-primary font-semibold")}>{dia.etiqueta}</span>
            <span
              className={cn("tf-tnum text-tf-lede font-semibold", dia.n === 0 && !dia.hoy && "text-muted-foreground")}
            >
              {dia.numero}
            </span>
            <span className="sr-only">: {dia.n === 1 ? "1 compromiso" : `${formatNumber(dia.n)} compromisos`}</span>
            <span
              aria-hidden="true"
              className="border-border order-first mb-1.5 flex h-14 w-full flex-col items-center justify-end gap-0.5 border-b pb-px"
            >
              {dia.n > visibles && (
                <span className="tf-tnum text-tf-micro text-muted-foreground font-medium">+{dia.n - visibles}</span>
              )}
              {Array.from({ length: visibles }, (_, indice) => (
                <span key={indice} className="bg-primary h-2 w-full max-w-10 flex-none rounded-sm" />
              ))}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/**
 * La clase de fecha en una palabra: el carril es estrecho y «Plazo de
 * presentación» se quedaba en «Plazo de…». La frase entera va para el lector.
 */
const FECHA_CORTA: Record<string, string> = {
  plazo: "Plazo",
  accion: "Acción",
  fin_contrato: "Fin de contrato",
  relicitacion: "Relicitación",
  hito_pliego: "Pliego",
};

function fechaCorta(item: PipelineAgendaItem): string {
  if (esFechaCalculada(item)) return "Calculada";
  return (item.due_kind && FECHA_CORTA[item.due_kind]) || tipoDeFecha(item);
}

/** Compromisos que se enseñan por carril; el resto, en la agenda. */
const MAX_POR_CARRIL = 3;

const CARRIL_POR_TONO: Record<TonoCarril, { caja: string; titulo: string }> = {
  vencido: { caja: "border-destructive/30 bg-destructive/5", titulo: "text-destructive" },
  hoy: { caja: "border-primary-line bg-primary-hover", titulo: "text-primary" },
  dia: { caja: "border-divider", titulo: "text-foreground" },
};

/**
 * Un compromiso dentro de su carril. El vocabulario (icono, chip, clase de
 * fecha) es el de la Agenda (`agenda-meta.ts`): la misma fila se lee igual
 * entres por donde entres.
 */
function TarjetaCompromiso({ item }: { item: PipelineAgendaItem }) {
  const Icono = ICONOS[claseDeIcono(item)];
  return (
    <Link
      href={destinoDe(item)}
      className="border-divider bg-card hover:border-primary-line-strong active:bg-primary-selected flex min-w-0 flex-col gap-1 rounded-md border px-2 py-1.5 transition-colors active:duration-0"
    >
      <span className="flex items-center gap-1.5">
        <Icono className="text-muted-foreground h-3 w-3 flex-none" aria-hidden="true" />
        <span className="sr-only">
          {etiquetaKind(item)} · {item.hito ? origenDelHito(item.hito) : tipoDeFecha(item)}:
        </span>
        <span aria-hidden="true" className="text-tf-micro text-muted-foreground min-w-0 flex-1 truncate">
          {fechaCorta(item)}
        </span>
        <span className={cn(FORMA_CHIP_PLAZO, "flex-none", claseChip(item))}>{plazoChip(item)}</span>
      </span>
      <span className="text-tf-body line-clamp-2 leading-snug font-medium">{tituloDe(item)}</span>
      {(item.hito ? item.titulo : item.organo) && (
        <span className="text-tf-micro text-muted-foreground truncate">
          {/* «Visita» no dice de qué licitación es; el órgano tampoco. */}
          {item.hito ? item.titulo : item.organo}
        </span>
      )}
      {!!item.importe_eur && (
        <span className="tf-tnum text-tf-meta font-semibold">{formatCompactCurrency(item.importe_eur)}</span>
      )}
    </Link>
  );
}

/**
 * La semana de «Tu día»: un carril por día con algo que hacer, lo vencido
 * delante y los días sin nada juntos en un hueco estrecho. En escritorio va en
 * fila, como un calendario; en un teléfono, en columna, día bajo día.
 */
export function SemanaEnCarriles({ tramos }: { tramos: TramoSemana[] }) {
  return (
    <div className="relative md:overflow-x-auto">
      <ol className="flex flex-col gap-2 md:min-w-[720px] md:flex-row md:items-stretch">
        {tramos.map((tramo) => {
          if (tramo.tipo === "libre") {
            return (
              <li
                key={tramo.clave}
                className="bg-muted/40 text-tf-micro text-muted-foreground flex items-center gap-2 rounded-md px-2.5 py-1.5 md:w-[84px] md:flex-none md:flex-col md:justify-center md:text-center"
              >
                <span className="tf-tnum font-medium">{tramo.etiqueta}</span>
                <span>sin compromisos</span>
              </li>
            );
          }
          const estilo = CARRIL_POR_TONO[tramo.tono];
          const ocultos = tramo.items.length - MAX_POR_CARRIL;
          return (
            <li
              key={tramo.clave}
              className={cn("flex min-w-0 flex-col gap-1.5 rounded-md border p-2 md:flex-1 md:basis-0", estilo.caja)}
            >
              <h3 className={cn("tf-tnum text-tf-meta px-0.5 font-semibold", estilo.titulo)}>{tramo.etiqueta}</h3>
              {tramo.items.slice(0, MAX_POR_CARRIL).map((item) => (
                <TarjetaCompromiso key={claveDe(item)} item={item} />
              ))}
              {ocultos > 0 && (
                <Link
                  href="/mi-pipeline?vista=agenda"
                  className="text-tf-micro text-muted-foreground hover:text-foreground px-0.5 font-medium transition-colors"
                >
                  {ocultos} más en la agenda
                </Link>
              )}
              {tramo.items.length === 0 && <p className="text-tf-micro text-muted-foreground px-0.5">Nada vence hoy</p>}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
