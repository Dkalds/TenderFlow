"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { prefijoCpv } from "@/components/competitors/socios-ute";
import { useActiveOrganizationId } from "@/hooks/use-organization";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { organizationKeys, perfilKeys, pursuitKeys, radarKeys, watchlistKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import type { EmpresaRow } from "../../competencia/_hooks/use-maestro";
import { claveReferencia } from "../_lib/borrador";
import { torresDe } from "../_lib/primer-dia";

type Adjudicacion = Schemas["CompetitiveCompanyAwardDTO"];

export interface PropuestaImportacion {
  nif: string | null;
  razon_social?: string | null;
  tecnologias: string[];
  cpvs: string[];
  ccaas: string[];
  referencias: Array<{
    organo: string;
    importe_eur: number | null;
    anio: number;
    tecnologia: string | null;
    expediente_id: string | null;
  }>;
}

function unicos(valores: (string | null | undefined)[], tope: number): string[] {
  return [...new Set(valores.map((v) => v?.trim() ?? "").filter((v) => v.length > 0))].slice(0, tope);
}

/** Construye la propuesta de perfil desde el histórico real de adjudicaciones. Pura. */
export function construirPropuestaEmpresa(empresa: EmpresaRow, historial: Adjudicacion[]): PropuestaImportacion {
  const anioActual = new Date().getUTCFullYear();
  const tecnologias = torresDe(historial).map(({ tecnologia }) => tecnologia);
  const cpvs = unicos(
    historial.map((f) => prefijoCpv(f.cpv)),
    5,
  );
  const ccaas = unicos(
    historial.map((f) => f.ccaa),
    5,
  );
  const vistos = new Set<string>();
  const referencias: PropuestaImportacion["referencias"] = [];
  for (const fila of historial) {
    const anio = fila.fecha_adjudicacion ? Number.parseInt(fila.fecha_adjudicacion.slice(0, 4), 10) : Number.NaN;
    if (!Number.isFinite(anio) || anio < anioActual - 3 || anio > anioActual) continue;
    const organo = fila.organo_contratacion?.trim();
    if (!organo) continue;
    const clave = fila.licitacion_id || `${organo}:${anio}`;
    if (vistos.has(clave)) continue;
    vistos.add(clave);
    referencias.push({
      organo,
      importe_eur: fila.importe_adjudicado ?? null,
      anio,
      tecnologia: fila.tecnologia?.split(",")[0]?.trim() || null,
      expediente_id: fila.licitacion_id ?? null,
    });
  }
  return {
    nif: empresa.nif_canonico?.trim() || null,
    razon_social: empresa.nombre_canonico,
    tecnologias,
    cpvs,
    ccaas,
    referencias: referencias.slice(0, 20),
  };
}

/**
 * Importación en un clic confirmado desde el histórico de una empresa del maestro.
 *
 * Usa los endpoints existentes de ajustes, NIFs y capacidad: al guardar
 * `tecnologias`/`cpvs` en `/settings`, el backend dispara además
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

      if (propuesta.tecnologias.length > 0 || propuesta.cpvs.length > 0 || propuesta.ccaas.length > 0) {
        const s = await fetchWithAuth<Schemas["OrganizationSettingsOut"]>(
          `/api/v1/organizations/${organizationId}/settings`,
        );
        await apiMutate("PUT", `/api/v1/organizations/${organizationId}/settings`, {
          tecnologias: unicos([...(s.tecnologias ?? []), ...propuesta.tecnologias], 30),
          cpvs: unicos([...(s.cpvs ?? []), ...propuesta.cpvs], 30),
          ccaas: unicos([...(s.ccaas ?? []), ...propuesta.ccaas], 19),
          importe_min: s.importe_min ?? null,
          importe_max: s.importe_max ?? null,
          procedimientos_excluidos: s.procedimientos_excluidos ?? [],
          tipos_organo: s.tipos_organo ?? [],
          datos_licitador: s.datos_licitador ?? null,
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

      if (propuesta.referencias.length > 0) {
        const capActual = await fetchWithAuth<Schemas["OrganizationCapabilitiesOut"]>(
          `/api/v1/organizations/${organizationId}/capabilities`,
        );
        const previas = capActual.referencias ?? [];
        const clavesPrevias = new Set(previas.map(claveReferencia));
        const nuevas = propuesta.referencias.filter((r) => !clavesPrevias.has(claveReferencia(r)));
        if (nuevas.length > 0) {
          await apiMutate("PUT", `/api/v1/organizations/${organizationId}/capabilities`, {
            certificaciones: capActual.certificaciones ?? [],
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
        propuesta.cpvs.length > 0 ? `${propuesta.cpvs.length} CPV` : null,
        propuesta.nif ? `NIF ${propuesta.nif}` : null,
        propuesta.referencias.length > 0 ? `${propuesta.referencias.length} referencias` : null,
      ].filter(Boolean);
      toast.success("Perfil importado a tu organización", {
        description: partes.length ? `${partes.join(" · ")} y alerta diaria lista.` : undefined,
      });
    },
  });
}
