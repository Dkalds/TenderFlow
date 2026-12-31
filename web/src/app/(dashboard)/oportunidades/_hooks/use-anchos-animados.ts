"use client";

import * as React from "react";
import { suave } from "../_lib/rio";

const DURACION = 700;

/**
 * El río se ensancha hasta su medida nueva en vez de saltar: al mover una
 * tarjeta se ve de qué fase sale el importe y a cuál va. Con movimiento
 * reducido, cambia de golpe.
 */
export function useAnchosAnimados(anchos: readonly number[]): readonly number[] {
  const [pintados, setPintados] = React.useState(anchos);
  const ultimos = React.useRef(anchos);
  const clave = anchos.join();

  React.useEffect(() => {
    const desde = ultimos.current;
    if (desde.join() === clave) return;
    const hasta = clave.split(",").map(Number);
    const dura = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : DURACION;
    let inicio: number | null = null;
    let cuadro = requestAnimationFrame(function paso(ahora) {
      inicio ??= ahora;
      const avance = dura ? suave(0, dura, ahora - inicio) : 1;
      const siguiente = hasta.map((ancho, i) => desde[i] + (ancho - desde[i]) * avance);
      ultimos.current = siguiente;
      setPintados(siguiente);
      if (avance < 1) cuadro = requestAnimationFrame(paso);
    });
    return () => cancelAnimationFrame(cuadro);
  }, [clave]);

  return pintados;
}
