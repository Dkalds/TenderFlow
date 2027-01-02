"use client";

import { useEffect } from "react";
import { useQueryState } from "nuqs";
import { usePushAlDia } from "@/hooks/use-avisos-push";

/** No pinta nada. Diferido: solo lo carga quien activó los avisos en este navegador. */
export function PushAlDia() {
  usePushAlDia();
  // La organización del aviso ya la eligió `organization-store.ts`: si se queda en la URL,
  // recargar la volvería a elegir.
  const [org, setOrg] = useQueryState("org");
  useEffect(() => {
    if (org) void setOrg(null);
  }, [org, setOrg]);
  return null;
}
