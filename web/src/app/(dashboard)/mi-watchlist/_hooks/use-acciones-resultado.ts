"use client";

import { useRouter } from "next/navigation";
import { useOrganizationStore, useRolActivo } from "@/hooks/use-organization";
import { useCreatePursuit } from "@/hooks/use-pursuits";
import { useDismissRadarTender, useRestoreRadarTender } from "@/hooks/use-radar";
import { toast } from "@/lib/toast";
import type { MatchItem } from "./watchlist-rule-types";

/**
 * Lo que se hace con un resultado sin salir de la lista. Son las acciones del
 * Radar y de la Agenda: descartar aquí también lo quita de esas dos, y abrir
 * una oportunidad que ya existe lleva a ella (el alta es idempotente).
 *
 * Los fallos los avisa el global de mutaciones con el `errorTitle` de cada una.
 */
export function useAccionesResultado() {
  const router = useRouter();
  const crear = useCreatePursuit({ errorTitle: "No se pudo abrir la oportunidad" });
  const descarte = useDismissRadarTender();
  const recuperar = useRestoreRadarTender();
  const setActiveOrganizationId = useOrganizationStore((state) => state.setActiveOrganizationId);
  const puede = useRolActivo() !== "viewer";

  return {
    /** Falso con el rol de solo lectura: la API rechaza las dos. */
    puede,
    abriendo: crear.isPending,
    abrir: ({ id_externo }: Pick<MatchItem, "id_externo">) =>
      crear.mutate(
        { licitacion_id: id_externo },
        {
          onSuccess: (pursuit) => {
            setActiveOrganizationId(pursuit.organization_id);
            router.push(`/oportunidades/${pursuit.id}`);
          },
        },
      ),
    // Con la promesa y no con el `onSuccess` de `mutate`, que no llega si el
    // componente se desmonta: descartar el último resultado se lleva la lista, y
    // el «Deshacer» no salía justo entonces.
    descartar: ({ id_externo, titulo }: MatchItem) =>
      descarte.mutateAsync({ idExterno: id_externo }).then(
        () =>
          toast("Señal descartada", {
            description: titulo ?? undefined,
            action: { label: "Deshacer", onClick: () => recuperar.mutate(id_externo) },
          }),
        () => undefined,
      ),
  };
}
