"use client";

import { useEffect, useRef } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "@/lib/toast";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";

export type WatchlistTab = "reglas" | "favoritos";

/** La pestaña, en `?tab=`: se comparte y sobrevive a recargar. */
export function usePestana() {
  const tab: WatchlistTab = useSearchParams().get("tab") === "favoritos" ? "favoritos" : "reglas";
  const setTab = (siguiente: WatchlistTab) => {
    const query = queryActual();
    if (siguiente === "reglas") query.delete("tab");
    else query.set("tab", siguiente);
    reemplazarQuery(query);
  };
  return [tab, setTab] as const;
}

/**
 * Vuelta del enlace de baja del correo.
 *
 * El backend pausa las reglas y redirige aquí con `?baja=<n>`. Sin este aviso,
 * quien pulsa el enlace aterriza en una lista de reglas que se han apagado
 * solas y no hay nada en pantalla que lo explique.
 */
export function useAvisoBajaCorreos(): void {
  const searchParams = useSearchParams();
  const router = useRouter();
  const bajaAvisada = useRef(false);

  useEffect(() => {
    const baja = searchParams.get("baja");
    if (baja === null || bajaAvisada.current) return;
    bajaAvisada.current = true;
    const pausadas = Number.parseInt(baja, 10);
    toast.info(
      Number.isFinite(pausadas) && pausadas > 0
        ? `Correos pausados: ${pausadas} regla(s) en pausa. Reactívalas desde aquí cuando quieras.`
        : "No había reglas activas que pausar.",
    );
    const params = new URLSearchParams(searchParams.toString());
    params.delete("baja");
    router.replace(params.size > 0 ? `?${params.toString()}` : "/mi-watchlist", {
      scroll: false,
    });
  }, [searchParams, router]);
}
