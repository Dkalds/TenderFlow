"use client";

import { useSearchParams } from "next/navigation";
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
