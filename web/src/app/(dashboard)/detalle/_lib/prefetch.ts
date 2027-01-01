import type { SearchParamsServidor } from "@/lib/filter-params";
import { licitacionKeys } from "@/lib/query-keys";
import type { ConsultaServidor } from "@/lib/server-prefetch";

/** Parámetro de la URL con la ficha abierta (`?lic=<id_externo>`). */
export const PARAMETRO_FICHA = "lic";

/**
 * Lo que `detalle/page.tsx` pide en servidor: la ficha que abra la URL (`?lic=`), con la
 * misma clave y la misma ruta que `useFichaAbierta`.
 *
 * La lista no: lo que está en plazo trae el Score de la organización activa, que el
 * servidor no conoce (`lib/server-prefetch.ts`, regla 2), y las cerradas son varios megas
 * que irían dentro del HTML.
 */
export function consultasDetalle(search: SearchParamsServidor): ConsultaServidor[] {
  const [ficha] = [search[PARAMETRO_FICHA]].flat();
  if (!ficha) return [];
  return [{ queryKey: licitacionKeys.detail(ficha), path: `/api/v1/licitaciones/${encodeURIComponent(ficha)}` }];
}
