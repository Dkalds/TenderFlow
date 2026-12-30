"use client";

import * as React from "react";
import { useSearchParams } from "next/navigation";
import type { OrganizacionActiva } from "@/hooks/use-organization";
import { llevarA } from "@/lib/llevar-a";

/** Cualquiera de estos gestos dice que la persona ya se mueve por su cuenta. */
const GESTOS = ["wheel", "touchstart", "pointerdown", "keydown"] as const;
/** Tope por si nadie toca nada: un lector de pantalla se desplaza sin gestos. */
const PLAZO_MS = 10_000;

/**
 * Lleva al panel que nombra el fragmento de la URL (`#capacidad`).
 *
 * El salto del navegador y el de Next llegan antes que los paneles, y cada panel
 * de encima crece al cargar sus datos: por eso se repite mientras el contenido
 * cambie de alto, hasta el primer gesto. Un `id` que no existe para ese rol o
 * en la organización personal no hace nada.
 */
export function useSaltoAlPanel(contenedor: React.RefObject<HTMLElement | null>, organizationId: OrganizacionActiva) {
  // Next estrena objeto con cada URL, también si solo cambia el fragmento: es
  // lo que avisa de un segundo enlace con la pestaña ya abierta.
  const params = useSearchParams();

  React.useEffect(() => {
    const id = window.location.hash.slice(1);
    if (!id || !contenedor.current) return;
    // Al empezar a observar avisa una vez: ese es el primer salto.
    const observador = new ResizeObserver(() => llevarA(id));
    observador.observe(contenedor.current);

    const escuchas = new AbortController();
    const soltar = () => {
      observador.disconnect();
      escuchas.abort();
      clearTimeout(plazo);
    };
    const plazo = setTimeout(soltar, PLAZO_MS);
    for (const gesto of GESTOS) {
      window.addEventListener(gesto, soltar, { capture: true, passive: true, signal: escuchas.signal });
    }
    return soltar;
  }, [contenedor, params, organizationId]);
}
