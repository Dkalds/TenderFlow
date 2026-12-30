"use client";

import { useEffect } from "react";

import { SITE_NAME } from "@/lib/site";

/**
 * Título de la pestaña del navegador con el nombre de lo que está abierto.
 *
 * El `title` de la ruta solo puede llevar el identificador: pedir el nombre
 * desde el servidor exigiría una llamada con sesión. Aquí se completa cuando la
 * pantalla ya tiene el dato; con `null` se deja el de la ruta.
 */
export function useTituloPestana(titulo: string | null | undefined): void {
  useEffect(() => {
    if (!titulo) return;
    const anterior = document.title;
    const propio = `${titulo} | ${SITE_NAME}`;
    document.title = propio;
    return () => {
      // Al navegar, Next ya ha puesto el de la ruta nueva: no se pisa.
      if (document.title === propio) document.title = anterior;
    };
  }, [titulo]);
}
