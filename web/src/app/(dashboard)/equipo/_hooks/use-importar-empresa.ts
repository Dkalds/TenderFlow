"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useActiveOrganizationId } from "@/hooks/use-organization";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { organizationKeys, perfilKeys, pursuitKeys, radarKeys, watchlistKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { claveReferencia } from "../_lib/borrador";

export interface PropuestaImportacion {
  nif: string | null;
  razon_social?: string | null;
  tecnologias: string[];
  /** Estos dos, solo si los marca: dejarían fuera licitaciones que podría ganar. Los CPV no se ofrecen. */
  ccaas?: string[];
  importe_min?: number;
  datos_licitador?: { domicilio?: string; pyme?: boolean };
  referencias: Schemas["OrganizationReferencia"][];
  certificaciones?: Schemas["OrganizationCertification"][];
}

/** Las que admite el ámbito de una organización (`OrganizationSettings`). */
const TOPE_TECNOLOGIAS = 30;

/** De lo que propone el servidor, lo que se guarda en la organización. */
export const deLaPropuesta = ({
  nif,
  empresa,
  tecnologias,
  referencias,
}: Schemas["PropuestaDePerfil"]): PropuestaImportacion => ({
  nif,
  razon_social: empresa,
  tecnologias: tecnologias.map(({ tecnologia }) => tecnologia),
  referencias,
});

/**
 * Importación en un clic confirmado desde el histórico de una empresa del maestro.
 *
 * Usa los endpoints existentes de ajustes, NIFs y capacidad: al guardar
 * `tecnologias` en `/settings`, el backend dispara además
 * `asegurar_alerta_por_defecto` (B1) si la organización aún no tiene reglas.
 *
 * Va a la organización activa. `organizationId` nombra otra: la recién creada, que
 * este hook aún no conoce cuando se le pide importar.
 */
export function useImportarEmpresa() {
  const queryClient = useQueryClient();
  const activa = useActiveOrganizationId();

  return useMutation({
    meta: { errorTitle: "No se pudo importar el perfil de la empresa" },
    mutationFn: async ({
      organizationId = activa,
      ...propuesta
    }: PropuestaImportacion & { organizationId?: number | null }) => {
      if (typeof organizationId !== "number") {
        throw new Error("No hay organización activa para guardar el perfil.");
      }

      const { ccaas, importe_min, datos_licitador } = propuesta;
      const conTecnologias = propuesta.tecnologias.length > 0;
      if (conTecnologias || ccaas || importe_min || datos_licitador) {
        const { tecnologias = [] } = conTecnologias
          ? await fetchWithAuth<Schemas["OrganizationSettingsOut"]>(`/api/v1/organizations/${organizationId}/settings`)
          : {};
        // El PUT solo cambia las claves que lleva: el resto del ámbito se queda como estaba.
        await apiMutate("PUT", `/api/v1/organizations/${organizationId}/settings`, {
          ...(conTecnologias && {
            tecnologias: [...new Set([...tecnologias, ...propuesta.tecnologias])].slice(0, TOPE_TECNOLOGIAS),
          }),
          ccaas,
          importe_min,
          datos_licitador,
        });
      }

      if (propuesta.nif) {
        const nifsActuales = await fetchWithAuth<Schemas["OrganizationNifsOut"]>(
          `/api/v1/organizations/${organizationId}/nifs`,
        );
        // El PUT reemplaza la lista entera: los que ya había van con su razón social y su «principal».
        const nifs: Schemas["OrganizationNif"][] = (nifsActuales.nifs ?? []).map(
          ({ nif, razon_social, principal }) => ({ nif, razon_social, principal }),
        );
        if (!nifs.some(({ nif }) => nif === propuesta.nif)) {
          // El primero es con el que se presenta: sin marcarlo, un segundo NIF dejaría los documentos sin razón social.
          nifs.push({ nif: propuesta.nif, razon_social: propuesta.razon_social, principal: nifs.length === 0 });
          await apiMutate("PUT", `/api/v1/organizations/${organizationId}/nifs`, { nifs });
        }
      }

      const { certificaciones = [] } = propuesta;
      if (propuesta.referencias.length > 0 || certificaciones.length > 0) {
        const capActual = await fetchWithAuth<Schemas["OrganizationCapabilitiesOut"]>(
          `/api/v1/organizations/${organizationId}/capabilities`,
        );
        const previas = capActual.referencias ?? [];
        const clavesPrevias = new Set(previas.map(claveReferencia));
        const nuevas = propuesta.referencias.filter((r) => !clavesPrevias.has(claveReferencia(r)));
        const acreditadas = capActual.certificaciones ?? [];
        const porAcreditar = certificaciones.filter(
          (una) => !acreditadas.some((otra) => otra.nombre === una.nombre && otra.vigente_hasta === una.vigente_hasta),
        );
        if (nuevas.length > 0 || porAcreditar.length > 0) {
          await apiMutate("PUT", `/api/v1/organizations/${organizationId}/capabilities`, {
            certificaciones: [...acreditadas, ...porAcreditar],
            facturacion: capActual.facturacion ?? [],
            referencias: [...previas, ...nuevas],
            perfiles_equipo: capActual.perfiles_equipo ?? [],
          });
        }
      }
      return propuesta;
    },
    // También si falla: son varias escrituras y las primeras pueden haber entrado.
    onSettled: (_propuesta, _error, { organizationId = activa }) => {
      if (typeof organizationId !== "number") return;
      void queryClient.invalidateQueries({ queryKey: organizationKeys.all });
      // Los paneles de debajo guardan la lista entera: con la de antes, borrarían lo importado.
      void queryClient.invalidateQueries({ queryKey: organizationKeys.nifs(organizationId) });
      void queryClient.invalidateQueries({ queryKey: organizationKeys.capabilities(organizationId) });
      void queryClient.invalidateQueries({ queryKey: organizationKeys.settings(organizationId) });
      void queryClient.invalidateQueries({ queryKey: radarKeys.scoring });
      void queryClient.invalidateQueries({ queryKey: perfilKeys.calculado });
      void queryClient.invalidateQueries({ queryKey: watchlistKeys.rules });
      void queryClient.invalidateQueries({ queryKey: pursuitKeys.all });
    },
    onSuccess: (propuesta) => {
      const partes = [
        propuesta.tecnologias.length > 0 ? `${propuesta.tecnologias.length} tecnologías` : null,
        propuesta.nif ? `NIF ${propuesta.nif}` : null,
        propuesta.referencias.length > 0 ? `${propuesta.referencias.length} referencias` : null,
        ...(propuesta.certificaciones ?? []).map(({ nombre }) => nombre),
      ].filter(Boolean);
      // La alerta sale de las tecnologías: sin ellas no hay ninguna que anunciar.
      const alerta = propuesta.tecnologias.length > 0 ? " y alerta diaria lista" : "";
      toast.success("Perfil importado a tu organización", {
        description: partes.length ? `${partes.join(" · ")}${alerta}.` : undefined,
      });
    },
  });
}
