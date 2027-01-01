"use client";

import { useEffect, useRef, useState } from "react";
import { teclaDeOtroControl } from "@/hooks/use-keyboard-shortcuts";
import { pasosDeFicha } from "./use-ficha-completa";

export interface DetalleTeclado {
  /** Fila sobre la que actúan los atajos, recortada al tamaño de la página. */
  cursor: number;
  setCursor: React.Dispatch<React.SetStateAction<number>>;
}

/**
 * Teclado de la tabla: J/K recorren, ⏎ abre la ficha, S sigue la licitación, Esc
 * cierra. Se ignora si el foco está en un campo de texto.
 *
 * Esc cierra primero el comparador y sólo después la ficha: es el orden de
 * apilamiento que ve el usuario, y cerrar la ficha por debajo del comparador
 * dejaría abierto lo que está encima.
 *
 * Con la ficha completa en pantalla no hay tabla que recorrer: J/K abren la
 * licitación siguiente o la anterior de la página (y el cursor las sigue, para
 * volver a la tabla en la fila donde se estaba), S marca la abierta y las
 * flechas se quedan para desplazar la ficha.
 */
export function useDetalleTeclado({
  mergedRows,
  detailId,
  showComparator,
  closeComparator,
  closeDetail,
  openDetail,
  toggleFavorite,
  fichaCompleta = false,
}: {
  mergedRows: ReadonlyArray<{ id_externo: string }>;
  detailId: string | null;
  showComparator: boolean;
  closeComparator: () => void;
  closeDetail: () => void;
  openDetail: (id: string) => void;
  toggleFavorite: (id: string) => void;
  /** La ficha completa ocupa el sitio de la tabla. */
  fichaCompleta?: boolean;
}): DetalleTeclado {
  const [cursor, setCursor] = useState(0);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target instanceof HTMLElement ? event.target : null;
      const tag = target?.tagName ?? "";
      if (event.key === "Escape") {
        // Escape cierra el comparador o la ficha salvo mientras se escribe;
        // dentro del Sheet de la ficha también, que es lo que se espera de él.
        if (tag === "INPUT" || tag === "TEXTAREA" || target?.isContentEditable) return;
        // Ya la atendió un menú que tenía encima: cerrar también la ficha serían dos cosas por una tecla.
        if (event.defaultPrevented) return;
        if (event.metaKey || event.ctrlKey || event.altKey) return;
        if (showComparator) closeComparator();
        else if (detailId) closeDetail();
        return;
      }
      if (teclaDeOtroControl(event)) return;
      if (!mergedRows.length) return;
      const key = event.key.toLowerCase();
      if (fichaCompleta) {
        if (key === "j" || key === "k") {
          const paso = pasosDeFicha(mergedRows, detailId)[key === "j" ? "siguiente" : "anterior"];
          if (!paso) return;
          event.preventDefault();
          setCursor(paso.indice);
          openDetail(paso.id);
        } else if (key === "s" && detailId) {
          event.preventDefault();
          toggleFavorite(detailId);
        }
        return;
      }
      const current = mergedRows[Math.min(cursor, mergedRows.length - 1)];
      if (key === "j" || event.key === "ArrowDown") {
        event.preventDefault();
        setCursor((index) => Math.min(index + 1, mergedRows.length - 1));
      } else if (key === "k" || event.key === "ArrowUp") {
        event.preventDefault();
        setCursor((index) => Math.max(index - 1, 0));
      } else if (key === "s") {
        event.preventDefault();
        if (current) toggleFavorite(current.id_externo);
      } else if (event.key === "Enter") {
        // ⏎ sobre un enlace o un botón (el rail, «Ver en PLACSP», «Cerrar
        // ficha», la paginación) es de ese control: escuchando en `window`, el
        // `preventDefault` lo cancelaba y abría la fila del cursor.
        if (target?.closest('a, button, select, [role="button"]')) return;
        event.preventDefault();
        if (current) openDetail(current.id_externo);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [
    mergedRows,
    cursor,
    detailId,
    showComparator,
    closeComparator,
    closeDetail,
    openDetail,
    // Cambia en cada render, y hace falta: la de antes no sabe lo que se acaba de seguir.
    toggleFavorite,
    fichaCompleta,
  ]);

  // La fila del cursor se mantiene a la vista al recorrer con teclado. Con la ficha completa no hay
  // fila: se acerca al volver, y solo si desde ella se pasó a otra licitación.
  const acercada = useRef(cursor);
  useEffect(() => {
    const fila = document.querySelector<HTMLElement>('[data-detalle-row="cursor"]');
    if (!fila || acercada.current === cursor) return;
    acercada.current = cursor;
    // Los rótulos van pegados arriba: sin este margen, al subir la fila queda debajo.
    const rotulos = fila.closest("table")?.tHead?.rows[0];
    if (rotulos) fila.style.scrollMarginTop = `${rotulos.offsetHeight}px`;
    fila.scrollIntoView({ block: "nearest" });
  }, [cursor, fichaCompleta]);

  return { cursor, setCursor };
}
