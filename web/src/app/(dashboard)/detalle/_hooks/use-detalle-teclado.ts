"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { teclaDeOtroControl } from "@/hooks/use-keyboard-shortcuts";
import { pasosDeFicha } from "./use-ficha-completa";

const FILA_DEL_CURSOR = '[data-detalle-row="cursor"]';

function acercar(fila: HTMLElement) {
  // Los rótulos y el encabezado del grupo van pegados arriba: sin este margen, al subir la fila queda debajo.
  const rotulos = fila.closest("table")?.tHead?.rows[0];
  const grupo = fila.closest("tbody")?.querySelector<HTMLElement>('[scope="rowgroup"]');
  if (rotulos) fila.style.scrollMarginTop = `${rotulos.offsetHeight + (grupo?.offsetHeight ?? 0)}px`;
  fila.scrollIntoView({ block: "nearest" });
}

export interface DetalleTeclado {
  /** Fila sobre la que actúan los atajos. Puede pasarse de la última si la lista ha menguado. */
  cursor: number;
  setCursor: React.Dispatch<React.SetStateAction<number>>;
  /** La fila que ha recibido el foco pasa a ser la del cursor. Ya está a la vista: no se desplaza nada. */
  alEnfocar: (indice: number) => void;
}

/**
 * Teclado de la tabla: J/K recorren, ⏎ abre la ficha, S sigue la licitación, Esc
 * cierra. Se ignora si el foco está en un campo de texto.
 *
 * J/K llevan el foco a la fila: la del cursor y la del foco son siempre la misma, y ⏎ o
 * S no pueden actuar sobre otra. Con una ficha abierta, abren la siguiente o la anterior.
 *
 * Esc cierra primero el comparador y sólo después la ficha: es el orden de
 * apilamiento que ve el usuario, y cerrar la ficha por debajo del comparador
 * dejaría abierto lo que está encima.
 *
 * Con la ficha completa en pantalla no hay tabla que recorrer: el cursor las sigue, para
 * volver a la tabla en la fila donde se estaba, S marca la abierta y las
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
  vista,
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
  /** Al cambiar (otro orden u otros filtros) el cursor vuelve a la primera. */
  vista?: string;
}): DetalleTeclado {
  const [cursor, setCursor] = useState(0);
  const [vistaDelCursor, setVistaDelCursor] = useState(vista);
  if (vistaDelCursor !== vista) {
    setVistaDelCursor(vista);
    setCursor(0);
  }
  /** El cursor lo acaba de mover una tecla: la fila se lleva el foco. */
  const porTeclado = useRef(false);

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
      // Lo que ya ha atendido otro (la fila enfocada, las flechas del campo de filtrar) no se hace dos veces.
      if (event.defaultPrevented || teclaDeOtroControl(event)) return;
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
      const ultima = mergedRows.length - 1;
      const aqui = Math.min(cursor, ultima);
      const current = mergedRows[aqui];
      const paso = key === "j" || event.key === "ArrowDown" ? 1 : key === "k" || event.key === "ArrowUp" ? -1 : 0;
      if (paso) {
        event.preventDefault();
        // Con una ficha al lado se parte de ella, aunque el cursor esté en otra (se llegó por un enlace).
        const abierta =
          detailId && current.id_externo !== detailId ? pasosDeFicha(mergedRows, detailId).posicion : null;
        const destino = Math.max(0, Math.min((abierta?.indice ?? aqui) + paso, ultima));
        // En el borde el cursor no cambia y no hay efecto que lleve el foco: se lleva aquí.
        const fila = destino === cursor && document.querySelector<HTMLElement>(FILA_DEL_CURSOR);
        if (fila) {
          acercar(fila);
          fila.focus({ preventScroll: true });
        } else porTeclado.current = true;
        setCursor(destino);
        if (detailId && mergedRows[destino].id_externo !== detailId) openDetail(mergedRows[destino].id_externo);
      } else if (key === "s") {
        event.preventDefault();
        toggleFavorite(current.id_externo);
      } else if (event.key === "Enter") {
        // ⏎ sobre un enlace o un botón (el rail, «Ver en PLACSP», «Cerrar
        // ficha», «Ver más») es de ese control: escuchando en `window`, el
        // `preventDefault` lo cancelaba y abría la fila del cursor.
        if (target?.closest('a, button, select, [role="button"]')) return;
        event.preventDefault();
        openDetail(current.id_externo);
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
    const conTecla = porTeclado.current;
    porTeclado.current = false;
    const fila = document.querySelector<HTMLElement>(FILA_DEL_CURSOR);
    if (!fila) return;
    if (acercada.current !== cursor) {
      acercada.current = cursor;
      acercar(fila);
    }
    if (conTecla) fila.focus({ preventScroll: true });
  }, [cursor, fichaCompleta]);

  // Otra vista (deshacer, «Atrás») lleva el cursor a la primera; la fila con el foco puede seguir ahí, en otro sitio.
  useEffect(() => {
    const [con, del] = [document.activeElement, document.querySelector<HTMLElement>(FILA_DEL_CURSOR)];
    if (con !== del && con instanceof HTMLTableRowElement) del?.focus({ preventScroll: true });
  }, [vista]);

  const alEnfocar = useCallback((indice: number) => {
    acercada.current = indice;
    setCursor(indice);
  }, []);

  return { cursor, setCursor, alEnfocar };
}
