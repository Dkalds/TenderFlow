"use client";

import { useLayoutEffect, useState, type RefObject } from "react";
import type { Caja } from "../_lib/carta";
import type { Medidas } from "../_lib/plano";

const AIRE = 8;
/**
 * La ficha más alta, la de los cinco días seguidos (355 px), con su aire arriba y
 * abajo: se reserva siempre, o al cambiar de ficha se moverían los puntos.
 */
const ALTO_FICHA = 355 + 2 * AIRE;
/** Lo que la ficha monta sobre el mapa en una pantalla estrecha (`-mt-21`). */
const FICHA_MONTADA = 84;

/**
 * El tamaño del mapa y los huecos que le quedan. Los rótulos no se estiran con la
 * pantalla, así que se colocan en píxeles y contando con lo que ya hay delante:
 * todo lo marcado con `data-ocupa` dentro de `[data-carta]`.
 *
 * `clave` cambia cuando aparece o desaparece algo de eso; si solo cambia de
 * tamaño lo ve el `ResizeObserver`.
 */
export function useMedidas(lienzo: RefObject<HTMLElement | null>, clave: string): Medidas | null {
  const [medidas, setMedidas] = useState<Medidas | null>(null);

  useLayoutEffect(() => {
    const mapa = lienzo.current;
    const carta = mapa?.closest("[data-carta]");
    if (!mapa || !carta) return;
    const tapan = [...carta.querySelectorAll<HTMLElement>("[data-ocupa]")];
    const medir = () => {
      const { left, top, width: ancho, height: alto } = mapa.getBoundingClientRect();
      if (!ancho || !alto) return;
      // Qué fondo toca lo decide la hoja de estilos; aquí se lee, para que nunca digan cosas distintas.
      const ancha = getComputedStyle(mapa).backgroundImage.includes("ancha");
      const ocupado = tapan.flatMap((el): Caja[] => {
        const r = el.getBoundingClientRect();
        if (!r.width) return [];
        const caja = {
          x0: r.left - left - AIRE,
          y0: r.top - top - AIRE,
          x1: r.right - left + AIRE,
          y1: r.bottom - top + AIRE,
        };
        if (el.dataset.ocupa !== "ficha") return [caja];
        return ancha
          ? [{ ...caja, y0: caja.y1 - ALTO_FICHA }]
          : [{ x0: 0, y0: alto - FICHA_MONTADA - AIRE, x1: ancho, y1: alto }];
      });
      const nuevas = { ancho, alto, ancha, ocupado };
      setMedidas((antes) => (JSON.stringify(antes) === JSON.stringify(nuevas) ? antes : nuevas));
    };
    medir();
    const observador = new ResizeObserver(medir);
    for (const el of [mapa, ...tapan]) observador.observe(el);
    return () => observador.disconnect();
  }, [lienzo, clave]);

  return medidas;
}
