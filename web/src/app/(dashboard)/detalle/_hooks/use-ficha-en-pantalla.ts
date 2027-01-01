"use client";

import { startTransition, useCallback, useState } from "react";
import { useRouter } from "next/navigation";
import { parseAsString, useQueryState } from "nuqs";
import { useModoInspector } from "../../radar/_hooks/use-media-query";
import { PARAMETRO_FICHA } from "../_lib/prefetch";
import { useFichaCompleta } from "./use-ficha-completa";
import { useTriajeResumen } from "./use-triaje-resumen";

/**
 * La licitación abierta y cómo se entra y se sale de ella: lo mismo en la lista en
 * plazo y en el histórico. Lo pinta `DetalleEspacio`.
 */
export function useFichaEnPantalla() {
  // Permalink de la ficha: ?lic=<id_externo>, con push al historial (atrás
  // cierra el inspector) y URL compartible desde cualquier fila.
  const [detailId, setDetailId] = useQueryState(
    PARAMETRO_FICHA,
    parseAsString.withOptions({ history: "push", shallow: true }),
  );
  const { intencion, cerrarTriaje } = useTriajeResumen();
  const [comparando, setComparando] = useState(false);
  const dejarDeComparar = useCallback(() => startTransition(() => setComparando(false)), []);
  const modo = useModoInspector();
  const ficha = useFichaCompleta({ modo, detailId });

  // La intención del correo es de la ficha con la que se llegó: otra no la hereda.
  const openDetail = useCallback(
    (id: string) => {
      if (id !== detailId) cerrarTriaje();
      // Pasar de una ficha a otra no suma pasos: «Atrás» vuelve a la lista y no a cada una de las vistas.
      void setDetailId(id, detailId ? { history: "replace" } : undefined);
    },
    [detailId, setDetailId, cerrarTriaje],
  );

  const { cerrar: cerrarFichaCompleta } = ficha;
  const closeDetail = useCallback(() => {
    // startTransition: cerrar desmonta bloques pesados (IA, documentos,
    // eventos); diferirlo evita bloquear el hilo principal en el propio clic.
    startTransition(() => {
      void setDetailId(null, { history: "replace" });
      cerrarTriaje();
      cerrarFichaCompleta();
    });
  }, [setDetailId, cerrarTriaje, cerrarFichaCompleta]);

  // Volver de la ficha completa: a la pantalla desde la que se abrió o, si fue
  // esta, al inspector donde lo hay; en móvil, a la tabla.
  const router = useRouter();
  const { vuelta } = ficha;
  const volver = vuelta ? () => router.push(vuelta.href) : ficha.enMovil ? closeDetail : cerrarFichaCompleta;

  return {
    detailId,
    openDetail,
    closeDetail,
    volver,
    modo,
    ficha,
    intencion,
    cerrarTriaje,
    comparando,
    comparar: useCallback(() => setComparando(true), []),
    dejarDeComparar,
  };
}

export type FichaEnPantalla = ReturnType<typeof useFichaEnPantalla>;
