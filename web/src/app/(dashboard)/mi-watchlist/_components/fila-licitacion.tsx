"use client";

/**
 * Una licitación en las listas de Mi Watchlist: la misma fila para lo que trae
 * una regla y para lo marcado a mano.
 *
 * Desde `lg` los datos van en columnas que casan entre filas. Más estrecha, son
 * una línea encima del título y otra debajo, no una por dato: apilados, cabían
 * dos favoritos por pantalla.
 *
 * El plazo es lo que decide si hay algo que hacer, así que abre la fila, con el
 * mismo chip que la Agenda; la fecha, debajo.
 */

import type { ReactNode } from "react";
import { FORMA_CHIP_PLAZO } from "@/app/(dashboard)/mi-pipeline/_components/agenda/agenda-meta";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { type BandaPlazo, plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { estaCerrada } from "@/lib/estados";
import { cn, formatCurrency, formatDate } from "@/lib/utils";

/** Rojo y ámbar solo en la última semana: con toda la rampa, la columna entera iba de color. */
const CHIP_PLAZO: Record<BandaPlazo, string> = {
  critico: "bg-destructive/10 text-destructive",
  alto: "bg-warning/10 text-warning",
  medio: "bg-secondary text-foreground/80",
  holgado: "bg-secondary text-foreground/80",
  pasado: "bg-muted-foreground/10 text-muted-foreground",
};

function plazoCorto(dias: number): string {
  if (dias < 0) return "vencida";
  return dias === 0 ? "hoy" : `${dias} d`;
}

export interface LicitacionDeFila {
  id_externo: string;
  titulo?: string | null;
  importe?: number | null;
  fecha_limite?: string | null;
  estado?: string | null;
}

export function FilaLicitacion({
  licitacion,
  estado,
  acciones,
  children,
}: {
  licitacion: LicitacionDeFila;
  /** Bajo el importe: la chapa del estado. */
  estado?: ReactNode;
  acciones: ReactNode;
  /** Bajo el título: órgano, etiquetas, nota… */
  children?: ReactNode;
}) {
  const visual = plazoVisual(licitacion.fecha_limite);
  // Anulada o adjudicada antes de plazo: queda la fecha, no una cuenta atrás.
  const sinCuenta = visual !== null && visual.dias >= 0 && estaCerrada(licitacion.estado);
  const plazo = sinCuenta ? null : visual;
  return (
    <li className="group/fila flex flex-col gap-2 px-4 py-3 lg:flex-row lg:items-start lg:gap-4">
      <div className="tf-tnum text-tf-micro text-muted-foreground flex items-center gap-2 lg:w-[88px] lg:flex-none lg:flex-col lg:items-start lg:gap-1">
        {plazo && (
          <span className={cn(FORMA_CHIP_PLAZO, CHIP_PLAZO[plazo.banda])}>
            <span aria-hidden="true">{plazoCorto(plazo.dias)}</span>
            <span className="sr-only">{plazo.texto}</span>
          </span>
        )}
        <span>{visual ? formatDate(licitacion.fecha_limite) : "Sin fecha límite"}</span>
      </div>
      <div className="min-w-0 flex-1">
        <EnlaceFicha
          idExterno={licitacion.id_externo}
          className="text-tf-lede lg:text-tf-body line-clamp-2 leading-snug font-semibold hover:underline"
        >
          <TituloLicitacion titulo={licitacion.titulo ?? licitacion.id_externo} />
        </EnlaceFicha>
        {children}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 lg:contents">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 lg:w-28 lg:flex-none lg:flex-col lg:items-end">
          {licitacion.importe != null && (
            <span className="tf-tnum text-tf-body font-semibold">{formatCurrency(licitacion.importe)}</span>
          )}
          {estado}
        </div>
        <div className="flex flex-none items-center gap-1 lg:-my-1">{acciones}</div>
      </div>
    </li>
  );
}

/**
 * Una fila que se va se lleva el foco de su botón, y el teclado caía en `body`.
 * Pasa al mismo botón de la fila que ocupa su sitio, o de la anterior si era la
 * última. `selector` encuentra ese botón en cada fila.
 */
export function enfocarVecina(lista: HTMLElement | null, selector: string, indice: number) {
  requestAnimationFrame(() => {
    const botones = lista?.querySelectorAll<HTMLElement>(selector);
    if (botones?.length) botones[Math.min(indice, botones.length - 1)]?.focus();
  });
}
