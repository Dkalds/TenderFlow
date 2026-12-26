"use client";

/**
 * «Abrir oportunidad» desde un expediente: la crea, deja activa su
 * organización y lleva a ella. Lo comparten la ficha y las tarjetas del
 * Investigador.
 *
 * El alta es idempotente por organización y expediente: repetirla devuelve la
 * que ya existe. El fallo lo avisa el global de mutaciones (D6).
 */

import { useRouter } from "next/navigation";
import { useOrganizationStore } from "@/hooks/use-organization";
import { useCreatePursuit } from "@/hooks/use-pursuits";
import { toast } from "@/lib/toast";

export function useAbrirOportunidad(licitacionId: string) {
  const router = useRouter();
  const crear = useCreatePursuit({ errorTitle: "No se pudo abrir la oportunidad" });
  const setActiveOrganizationId = useOrganizationStore((state) => state.setActiveOrganizationId);

  const abrir = async () => {
    try {
      const pursuit = await crear.mutateAsync({ licitacion_id: licitacionId });
      setActiveOrganizationId(pursuit.organization_id);
      toast.success("Oportunidad abierta para el equipo");
      router.push(`/oportunidades/${pursuit.id}`);
    } catch {
      // El aviso lo da el global de mutaciones, con el título del hook (D6).
    }
  };

  return { abrir, abriendo: crear.isPending };
}
