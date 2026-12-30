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

/**
 * Teclado de la consola: J/K (o flechas) recorren, S sigue, X descarta, ⏎ abre
 * la ficha. Crear la oportunidad no tiene tecla: la ve todo el equipo, así que
 * se pide con su botón después de leer.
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
  dismiss,
  toggleFollow,
}: {
  active: RadarTender | undefined;
  filas: number;
  activeIndex: number;
  setSelected: React.Dispatch<React.SetStateAction<number>>;
  dismiss: (tender: RadarTender) => void;
  toggleFollow: (tender: RadarTender) => void;
}): React.RefObject<HTMLDivElement | null> {
  React.useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target instanceof HTMLElement ? event.target : null;
      if (teclaDeOtroControl(event)) return;
      if (!filas) return;
      const key = event.key.toLowerCase();
      if (key === "j" || event.key === "ArrowDown") {
        event.preventDefault();
        setSelected((current) => Math.min(current + 1, filas - 1));
      } else if (key === "k" || event.key === "ArrowUp") {
        event.preventDefault();
        setSelected((current) => Math.max(current - 1, 0));
      } else if (key === "s") {
        event.preventDefault();
        if (active) toggleFollow(active);
      } else if (key === "x") {
        event.preventDefault();
        if (active) dismiss(active);
      } else if (event.key === "Enter") {
        if (target?.closest(CONTROLES_CON_INTRO_PROPIO)) return;
        event.preventDefault();
        if (active) abrirFicha(active.id_externo);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active, dismiss, filas, setSelected, toggleFollow]);

  const listRef = React.useRef<HTMLDivElement>(null);
  React.useEffect(() => {
    const node = listRef.current?.querySelector<HTMLElement>('[data-active="true"]');
    node?.scrollIntoView({ block: "nearest" });
  }, [activeIndex]);

  return listRef;
}
