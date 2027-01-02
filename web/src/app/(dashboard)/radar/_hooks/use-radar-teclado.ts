"use client";

import * as React from "react";
import { abrirFicha } from "@/components/ficha/enlace-ficha";
import { teclaDeOtroControl } from "@/hooks/use-keyboard-shortcuts";
import type { RadarTender } from "@/hooks/use-radar";

/**
 * Controles que ya hacen algo propio con Intro. El atajo global se aparta ante
 * ellos porque escucha en `window`: sin este filtro, pulsar Intro con el foco
 * en «Restaurar», en un segmento o en el propio botón de una fila hacía
 * `preventDefault()` —cancelando ese botón— y actuaba sobre la fila
 * *seleccionada*, que no tiene por qué ser la que se está mirando.
 *
 * Las filas entran aquí por su `role="button"`: su Intro lo resuelve el
 * `onKeyDown` de la fila, que sí sabe sobre qué índice está actuando.
 */
const CONTROLES_CON_INTRO_PROPIO = 'a, button, select, summary, [role="button"]';

const FILA = '[data-slot="radar-fila-seleccion"]';

export const filaActiva = () => document.querySelector<HTMLElement>(`[data-active="true"] ${FILA}`);

function enfocar(fila: HTMLElement | null | undefined) {
  fila?.scrollIntoView({ block: "nearest" });
  fila?.focus({ preventScroll: true });
}

/**
 * Teclado de la consola: J/K (o flechas) recorren, S sigue, X descarta, ⏎ abre
 * la ficha. Crear la oportunidad no tiene tecla: la ve todo el equipo, así que
 * se pide con su botón después de leer.
 *
 * J/K llevan el foco a la fila: la seleccionada y la del foco son la misma, y ⏎
 * no abre la que se pulsó antes.
 *
 * Se ignora mientras el foco está en un campo de texto, para no secuestrar la
 * escritura, y —en el caso de Intro— también ante cualquier control que ya
 * tenga su propia acción.
 *
 * Devuelve la ref de la lista: la fila seleccionada se mantiene a la vista al
 * navegar con teclado.
 */
export function useRadarTeclado({
  active,
  filas,
  activeIndex,
  setSelected,
  soloLee,
  dismiss,
  toggleFollow,
}: {
  active: RadarTender | undefined;
  filas: number;
  activeIndex: number;
  setSelected: React.Dispatch<React.SetStateAction<number>>;
  /** Con el rol de solo lectura, X no hace nada. */
  soloLee: boolean;
  dismiss: (tender: RadarTender) => void;
  toggleFollow: (tender: RadarTender) => void;
}): React.RefObject<HTMLDivElement | null> {
  const listRef = React.useRef<HTMLDivElement>(null);
  /** Una tecla acaba de pedir algo que puede sacar de la lista la fila con el foco. */
  const quitando = React.useRef(false);

  React.useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target instanceof HTMLElement ? event.target : null;
      if (teclaDeOtroControl(event)) return;
      if (!filas) return;
      const key = event.key.toLowerCase();
      const paso = key === "j" || event.key === "ArrowDown" ? 1 : key === "k" || event.key === "ArrowUp" ? -1 : 0;
      if (paso) {
        event.preventDefault();
        const destino = Math.max(0, Math.min(activeIndex + paso, filas - 1));
        setSelected(destino);
        enfocar(listRef.current?.querySelectorAll<HTMLElement>(FILA)[destino]);
      } else if (key === "s") {
        event.preventDefault();
        if (active) toggleFollow(active);
        quitando.current = true;
      } else if (key === "x" && !soloLee) {
        event.preventDefault();
        if (active) dismiss(active);
        quitando.current = true;
      } else if (event.key === "Enter") {
        if (target?.closest(CONTROLES_CON_INTRO_PROPIO)) return;
        event.preventDefault();
        if (active) abrirFicha(active.id_externo);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active, activeIndex, dismiss, filas, setSelected, soloLee, toggleFollow]);

  React.useEffect(() => {
    const node = listRef.current?.querySelector<HTMLElement>('[data-active="true"]');
    node?.scrollIntoView({ block: "nearest" });
  }, [activeIndex]);

  // La fila que quitan X o S se lleva el foco: lo recoge la que ocupa su sitio.
  const idActivo = active?.id_externo;
  React.useEffect(() => {
    if (quitando.current && document.activeElement === document.body) enfocar(filaActiva());
    quitando.current = false;
  }, [idActivo]);

  return listRef;
}
