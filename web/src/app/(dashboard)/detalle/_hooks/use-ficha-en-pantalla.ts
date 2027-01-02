"use client";

import { startTransition, useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { parseAsString, useQueryState } from "nuqs";
import { useModoInspector } from "../../radar/_hooks/use-media-query";
import { enfocarCursor } from "../_lib/foco";
import { PARAMETRO_FICHA } from "../_lib/prefetch";
import { useFichaCompleta } from "./use-ficha-completa";
import { useTriajeResumen } from "./use-triaje-resumen";

/** Al entrar en la ficha o salir de ella se quita lo que tenía el foco: sin esto se queda en `body`. */
function useFocoDeLaFicha(ahora: { modo: string; detailId: string | null; completa: boolean }) {
  const { modo, detailId, completa } = ahora;
  const antes = useRef(ahora);
  useEffect(() => {
    const previo = antes.current;
    antes.current = { modo, detailId, completa };
    // Al cargar la página el modo pasa del que supone el servidor al de verdad: ahí no se ha salido de nada.
    if (previo.modo !== modo || document.activeElement !== document.body) return;
    if (completa && !previo.completa) {
      document.querySelector<HTMLElement>("[data-ficha-completa]")?.focus({ preventScroll: true });
    } else if ((previo.detailId && !detailId) || (previo.completa && !completa)) {
      enfocarCursor({ preventScroll: true });
    }
  }, [modo, detailId, completa]);
}

/** La licitación abierta y cómo se entra y se sale de ella. Lo pinta `DetalleEspacio`. */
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
  useFocoDeLaFicha({ modo, detailId, completa: ficha.activa });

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
