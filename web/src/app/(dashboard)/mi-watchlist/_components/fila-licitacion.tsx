"use client";

/**
 * Una licitación en las listas de Mi Watchlist: la misma fila para lo que trae
 * una regla y para lo marcado a mano.
 *
 * Desde `lg` los datos van en columnas que casan entre filas. Más estrecha, el
 * importe y las acciones pasan a una línea debajo.
 *
 * El plazo es lo que decide si hay algo que hacer, así que abre la fila, con la
 * misma loseta que las oportunidades.
 */

import type { ReactNode } from "react";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { LosetaFecha } from "@/components/pursuits/pursuit-piezas";
import { plazoEnFrase, plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { estaCerrada } from "@/lib/estados";
import { filaQueSeCierra } from "@/lib/movimiento";
import { formatCurrency } from "@/lib/utils";

export interface LicitacionDeFila {
  id_externo: string;
  titulo?: string | null;
  importe?: number | null;
  fecha_limite?: string | null;
  estado?: string | null;
  /** Un sistema dinámico en el que aún se entra, aunque ya no tenga un plazo que enseñar. */
  admite_empresas?: boolean;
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
  acciones?: ReactNode;
  /** Bajo el título: órgano, etiquetas, nota… */
  children?: ReactNode;
}) {
  const plazo = plazoVisual(licitacion.fecha_limite);
  const vencida = plazo !== null && plazo.dias < 0;
  return (
    <li
      ref={filaQueSeCierra}
      className="group/fila flex flex-wrap items-start gap-x-4 gap-y-2 px-4 py-3 lg:flex-nowrap"
    >
      <LosetaFecha fecha={licitacion.fecha_limite} cerrada={vencida || estaCerrada(licitacion.estado)} />
      <div className="min-w-0 flex-1">
        <EnlaceFicha
          idExterno={licitacion.id_externo}
          className="text-tf-lede lg:text-tf-body line-clamp-2 leading-snug font-semibold hover:underline"
        >
          <TituloLicitacion titulo={licitacion.titulo ?? licitacion.id_externo} />
        </EnlaceFicha>
        {children}
      </div>
      <div className="flex w-full flex-wrap items-center justify-between gap-x-3 gap-y-2 lg:contents">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 lg:w-28 lg:flex-none lg:flex-col lg:items-end">
          {licitacion.importe != null && (
            <span className="tf-tnum text-tf-body font-semibold">{formatCurrency(licitacion.importe)}</span>
          )}
          {/* La loseta ya lo dice al lector de pantalla; a la vista solo da el día y el mes, sin el año.
              Una adjudicada dentro de plazo ya no cierra: lo dice su estado. */}
          {plazo && (vencida || !estaCerrada(licitacion.estado)) && (
            <span aria-hidden="true" className="tf-tnum text-tf-meta text-muted-foreground">
              {plazo.banda === "pasado" && !vencida ? "Venció hoy" : plazoEnFrase(plazo.dias)}
            </span>
          )}
          {!plazo && licitacion.admite_empresas && (
            <span className="text-tf-meta text-muted-foreground">Admite empresas</span>
          )}
          {estado}
        </div>
        <div className="flex flex-wrap items-center gap-1 lg:-my-1 lg:flex-none lg:flex-nowrap">{acciones}</div>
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
