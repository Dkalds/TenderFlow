"use client";

import * as React from "react";
import { suave } from "../_lib/rio";

const DURACION = 700;

/** La última forma pintada, fuera del componente que la pinta. */
export interface MemoriaRio {
  leer: () => readonly number[] | null;
  guardar: (forma: readonly number[]) => void;
}

export function memoriaDeRio(): MemoriaRio {
  let ultima: readonly number[] | null = null;
  return {
    leer: () => ultima,
    guardar: (forma) => {
      ultima = forma;
    },
  };
}

/**
 * El río se ensancha hasta su medida nueva en vez de saltar: al mover una
 * tarjeta se ve de qué fase sale el importe y a cuál va. Con movimiento
 * reducido, cambia de golpe.
 *
 * Con `memoria`, un río nuevo arranca con la forma del que se estaba viendo: en
 * la ficha, cada vista es un componente distinto.
 */
export function useAnchosAnimados(anchos: readonly number[], memoria?: MemoriaRio): readonly number[] {
  const [pintados, setPintados] = React.useState(() => memoria?.leer() ?? anchos);
  const propios = React.useRef(pintados);
  const clave = anchos.join();

  React.useEffect(() => {
    const desde = propios.current;
    memoria?.guardar(desde);
    if (desde.join() === clave) return;
    const hasta = clave.split(",").map(Number);
    const dura = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : DURACION;
    let inicio: number | null = null;
    let cuadro = requestAnimationFrame(function paso(ahora) {
      inicio ??= ahora;
      const avance = dura ? suave(0, dura, ahora - inicio) : 1;
      const siguiente = hasta.map((ancho, i) => desde[i] + (ancho - desde[i]) * avance);
      propios.current = siguiente;
      memoria?.guardar(siguiente);
      setPintados(siguiente);
      if (avance < 1) cuadro = requestAnimationFrame(paso);
    });
    return () => cancelAnimationFrame(cuadro);
  }, [clave, memoria]);

  return pintados;
}
