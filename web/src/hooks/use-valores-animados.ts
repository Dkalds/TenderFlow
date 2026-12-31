"use client";

import * as React from "react";

const DURACION = 700;

/**
 * Los valores de un dibujo pasan a su medida nueva en vez de saltar: al mover
 * una tarjeta se ve de qué fase del río sale el importe, y al cambiar un peso,
 * qué licitaciones suben o se hunden. Con movimiento reducido, o si cambia
 * cuántos hay, cambian de golpe.
 */
export function useValoresAnimados(valores: readonly number[]): readonly number[] {
  const [pintados, setPintados] = React.useState(valores);
  const ultimos = React.useRef(valores);
  const clave = valores.join();

  React.useEffect(() => {
    const desde = ultimos.current;
    if (desde.join() === clave) return;
    const hasta = clave === "" ? [] : clave.split(",").map(Number);
    const reducido = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const dura = reducido || desde.length !== hasta.length ? 0 : DURACION;
    let inicio: number | null = null;
    let cuadro = requestAnimationFrame(function paso(ahora) {
      inicio ??= ahora;
      const t = dura ? Math.min(1, (ahora - inicio) / dura) : 1;
      const avance = t * t * (3 - 2 * t);
      const siguiente = t < 1 ? hasta.map((valor, i) => desde[i] + (valor - desde[i]) * avance) : hasta;
      ultimos.current = siguiente;
      setPintados(siguiente);
      if (t < 1) cuadro = requestAnimationFrame(paso);
    });
    return () => cancelAnimationFrame(cuadro);
  }, [clave]);

  // Hasta el siguiente cuadro, los de antes no son los mismos elementos.
  return pintados.length === valores.length ? pintados : valores;
}
