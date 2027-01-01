"use client";

import { useState } from "react";

/**
 * Un límite que se mueve sobre el dibujo: vale lo movido hasta que se suelta, y lo pedido mientras llega
 * su respuesta.
 */
export function useLimite<T>(respondido: T | null, pedido: T | null) {
  const [movido, setMovido] = useState<{ desde: T | null; valor: T } | null>(null);
  const enMano = movido && movido.desde === pedido ? movido.valor : pedido;
  const valor = respondido === null ? null : (enMano ?? respondido);
  return {
    valor,
    /** No es el de la respuesta que se ve. */
    seMueve: valor !== respondido,
    mover: (nuevo: T) => setMovido({ desde: pedido, valor: nuevo }),
    soltar: () => setMovido(null),
  };
}
