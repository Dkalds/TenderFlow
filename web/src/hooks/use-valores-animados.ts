"use client";

import * as React from "react";

const DURACION = 700;

/** La última forma pintada, fuera del componente que la pinta. */
export interface MemoriaDibujo {
  leer: () => readonly number[] | null;
  guardar: (forma: readonly number[]) => void;
}

export function memoriaDeDibujo(): MemoriaDibujo {
  let ultima: readonly number[] | null = null;
  return {
    leer: () => ultima,
    guardar: (forma) => {
      ultima = forma;
    },
  };
}

/**
 * Los valores de un dibujo pasan a su medida nueva en vez de saltar: al mover
 * una tarjeta se ve de qué fase del río sale el importe, y al cambiar un peso,
 * qué licitaciones suben o se hunden. Con movimiento reducido, o si cambia
 * cuántos hay, cambian de golpe.
 *
 * Con `memoria`, un dibujo nuevo arranca con la forma del que se estaba viendo: en
 * la ficha de una oportunidad, cada vista es un componente distinto.
 */
export function useValoresAnimados(valores: readonly number[], memoria?: MemoriaDibujo): readonly number[] {
  const [pintados, setPintados] = React.useState(() => memoria?.leer() ?? valores);
  const ultimos = React.useRef(pintados);
  const clave = valores.join();

  React.useEffect(() => {
    const desde = ultimos.current;
    memoria?.guardar(desde);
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
      memoria?.guardar(siguiente);
      setPintados(siguiente);
      if (t < 1) cuadro = requestAnimationFrame(paso);
    });
    return () => cancelAnimationFrame(cuadro);
  }, [clave, memoria]);

  // Hasta el siguiente cuadro, los de antes no son los mismos elementos.
  return pintados.length === valores.length ? pintados : valores;
}
