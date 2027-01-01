"use client";

import { useCallback, useEffect, useRef } from "react";

/**
 * El `ref` de una caja con desplazamiento propio que se desmonta al abrir la ficha completa:
 * al volver a montarse sigue por donde iba. Al cambiar `vista` (otro orden u otros filtros)
 * vuelve arriba: lo que se pidió está al principio.
 */
export function useScrollGuardado(vista?: string) {
  const ibaPor = useRef(0);
  const montada = useRef<HTMLElement | null>(null);
  const vistaDeAntes = useRef(vista);
  useEffect(() => {
    if (vistaDeAntes.current === vista) return;
    vistaDeAntes.current = vista;
    ibaPor.current = 0;
    if (montada.current) montada.current.scrollTop = 0;
  }, [vista]);
  return useCallback((caja: HTMLElement | null) => {
    montada.current = caja;
    if (!caja) return;
    caja.scrollTop = ibaPor.current;
    const anotar = () => {
      ibaPor.current = caja.scrollTop;
    };
    caja.addEventListener("scroll", anotar, { passive: true });
    return () => {
      montada.current = null;
      caja.removeEventListener("scroll", anotar);
    };
  }, []);
}
