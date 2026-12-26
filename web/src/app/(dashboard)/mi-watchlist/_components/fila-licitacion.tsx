"use client";

/**
 * Una licitación en las listas de Mi Watchlist: la misma fila para lo que trae
 * una regla y para lo marcado a mano.
 *
 * En escritorio los datos van en columnas que casan entre filas. En móvil son
 * una línea bajo el título, o dos si las acciones no caben junto a los datos, no
 * una por dato: apilados, cabían dos favoritos por pantalla.
 *
 * El plazo es lo que decide si hay algo que hacer, así que va en días y con la
 * rampa de urgencia de Oportunidades; la fecha, debajo.
 */

import type { ReactNode } from "react";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { estaCerrada } from "@/lib/estados";
import { cn, formatCurrency, formatDate } from "@/lib/utils";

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
  /** Junto al plazo: la chapa del estado. */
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
    <li className="flex flex-col gap-1.5 px-4 py-2.5 sm:flex-row sm:items-center sm:gap-4">
      <div className="min-w-0 flex-1">
        <EnlaceFicha
          idExterno={licitacion.id_externo}
          className="line-clamp-2 text-tf-body font-medium hover:underline sm:line-clamp-1"
        >
          {licitacion.titulo ?? licitacion.id_externo}
        </EnlaceFicha>
        {children}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 sm:contents">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-tf-meta sm:flex-none sm:flex-nowrap sm:gap-4">
          {estado}
          {licitacion.importe != null && (
            <span className="tf-tnum font-medium sm:w-28 sm:text-right">{formatCurrency(licitacion.importe)}</span>
          )}
          <span className="tf-tnum sm:w-32 sm:text-right">
            <span className={cn("font-medium", plazo?.clases.texto ?? "text-muted-foreground")}>
              {plazo?.texto ?? (sinCuenta ? formatDate(licitacion.fecha_limite) : "Sin fecha límite")}
            </span>
            {plazo && (
              <span className="hidden text-tf-micro text-muted-foreground sm:block">
                {formatDate(licitacion.fecha_limite)}
              </span>
            )}
          </span>
        </div>
        <div className="flex flex-none items-center gap-1.5">{acciones}</div>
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
