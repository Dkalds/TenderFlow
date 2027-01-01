"use client";

import { useCallback, useRef } from "react";

/**
 * El `ref` de una caja con desplazamiento propio que se desmonta al abrir la ficha completa:
 * al volver a montarse sigue por donde iba.
 */
export function useScrollGuardado() {
  const ibaPor = useRef(0);
  return useCallback((caja: HTMLElement | null) => {
    if (!caja) return;
    caja.scrollTop = ibaPor.current;
    const anotar = () => {
      ibaPor.current = caja.scrollTop;
    };
    caja.addEventListener("scroll", anotar, { passive: true });
    return () => caja.removeEventListener("scroll", anotar);
  }, []);
}
