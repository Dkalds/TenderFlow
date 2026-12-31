import { filteredQueryKey, filteredQueryUrl, mergeFilteredParams } from "@/lib/filtered-query";
import type { ConsultaServidor } from "@/lib/server-prefetch";
import { diaISO, diaISOEnDias } from "@/lib/utils";
import { DIAS_EN_CARTA } from "./cierres";

/**
 * Los cierres de los próximos 30 días, lo único del Resumen que se pide en
 * servidor: depende sólo del ámbito de la URL, que el servidor lee igual que el
 * navegador. La agenda, el Radar y el tablero dependen de la organización activa
 * y se quedan en el cliente (ver `lib/server-prefetch.ts`, regla 2).
 *
 * `useCosta` pide con esta misma `baseKey`, URL y ventana; lo comprueba
 * `__tests__/prefetch.test.tsx`.
 */
export const CIERRES = {
  baseKey: ["analytics", "calendario-vencimientos", "costa"],
  url: "/api/v1/analytics/calendario/vencimientos",
} as const;

export const ventanaDeCierres = () => ({
  desde: diaISO(),
  hasta: diaISOEnDias(DIAS_EN_CARTA - 1),
  solo_abiertas: "true",
});

export function consultasResumen(filterParams: Record<string, string>): ConsultaServidor[] {
  const merged = mergeFilteredParams(filterParams, ventanaDeCierres());
  return [
    {
      queryKey: filteredQueryKey(CIERRES.baseKey, CIERRES.url, merged),
      path: filteredQueryUrl(CIERRES.url, merged),
    },
  ];
}
