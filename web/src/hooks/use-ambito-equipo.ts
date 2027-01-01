"use client";

/**
 * A qué acota el equipo lo que puntúa el Radar, dicho en una línea.
 *
 * El recorte se aplica en la API sin que nadie lo elija en pantalla: sin decirlo,
 * un Radar vacío se lee como que no hay nada publicado. Con una tecnología puesta
 * en la barra de ámbito la API no lo aplica; eso lo mira quien llama.
 */

import { useActiveOrganizationId } from "@/hooks/use-organization";
import { useOrganizationSettings } from "@/hooks/use-organization-settings";
import type { OrganizationSettings } from "@/lib/api-types";
import { nombreCortoTecnologia } from "@/lib/tecnologias";
import { formatCompactCurrency } from "@/lib/utils";

/** Donde se cambia, y donde quien no puede cambiarlo ve cuál es. */
export const RUTA_AMBITO_EQUIPO = "/equipo?tab=organizacion#tecnologias";

const LISTA = new Intl.ListFormat("es");
/** Hasta tres se nombran; más, se cuentan. */
const nombrar = (valores: readonly string[] = [], varios: string) =>
  valores.length > 3 ? `${valores.length} ${varios}` : LISTA.format(valores);

function rangoDeImporte(min: number | null | undefined, max: number | null | undefined): string {
  if (min != null && max != null) return `de ${formatCompactCurrency(min)} a ${formatCompactCurrency(max)}`;
  if (min != null) return `desde ${formatCompactCurrency(min)}`;
  return max != null ? `hasta ${formatCompactCurrency(max)}` : "";
}

/** `null` si no acota nada: en la configuración, la lista vacía es «sin restricción». */
export function ambitoEnTexto(ajustes: Partial<OrganizationSettings>): string | null {
  const organos = ajustes.tipos_organo?.length ?? 0;
  const excluidos = ajustes.procedimientos_excluidos?.length ?? 0;
  const partes = [
    nombrar(ajustes.tecnologias?.map(nombreCortoTecnologia), "tecnologías"),
    nombrar(
      ajustes.cpvs?.map((cpv) => `CPV ${cpv}`),
      "CPV",
    ),
    nombrar(ajustes.ccaas, "comunidades"),
    rangoDeImporte(ajustes.importe_min, ajustes.importe_max),
    organos > 0 && (organos === 1 ? "1 tipo de órgano" : `${organos} tipos de órgano`),
    excluidos > 0 && (excluidos === 1 ? "sin 1 procedimiento" : `sin ${excluidos} procedimientos`),
  ].filter(Boolean);
  return partes.join(" · ") || null;
}

/** `undefined` mientras no se sabe: no es lo mismo que no acotar. */
export function useAmbitoEquipo(): string | null | undefined {
  const { data } = useOrganizationSettings(useActiveOrganizationId());
  return data && ambitoEnTexto(data);
}
