"use client";

import { useRouter } from "next/navigation";
import { useOrganizationStore, useRolActivo } from "@/hooks/use-organization";
import { useCreatePursuit } from "@/hooks/use-pursuits";
import { useDismissRadarTender, useRestoreRadarTender } from "@/hooks/use-radar";
import { DIAS_POSPONER } from "@/lib/radar-alertas";
import { toast } from "@/lib/toast";
import type { MatchItem } from "./watchlist-rule-types";

/**
 * Lo que se hace con un resultado sin salir de la lista. Son las acciones del
 * Radar y de la Agenda: descartar o posponer aquí también lo quita de esas dos, y
 * abrir una oportunidad que ya existe lleva a ella (el alta es idempotente).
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

  // Con la promesa y no con el `onSuccess` de `mutate`, que no llega si el
  // componente se desmonta: descartar el último resultado se lleva la lista, y
  // el «Deshacer» no salía justo entonces.
  const apartar = ({ id_externo, titulo }: MatchItem, aviso: string, plazo?: { accion: "posponer"; dias: number }) =>
    descarte.mutateAsync({ idExterno: id_externo, ...plazo }).then(
      () =>
        toast(aviso, {
          description: titulo ?? undefined,
          action: { label: "Deshacer", onClick: () => recuperar.mutate(id_externo) },
        }),
      () => undefined,
    );

  return {
    /** Falso con el rol de solo lectura: la API las rechaza todas. */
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
    descartar: (fila: MatchItem) => apartar(fila, "Señal descartada"),
    posponer: (fila: MatchItem) =>
      apartar(fila, `Te lo recordamos en ${DIAS_POSPONER} días`, {
        accion: "posponer",
        dias: DIAS_POSPONER,
      }),
  };
}
