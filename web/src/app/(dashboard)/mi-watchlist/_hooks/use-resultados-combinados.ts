"use client";

import { useQuery } from "@tanstack/react-query";
import { fetchWithAuth } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { watchlistKeys } from "@/lib/query-keys";
import { conOrganizacion } from "@/lib/utils";
import type { OrganizacionActiva } from "@/hooks/use-organization";
import { dedupeMatches, type ResultadoCombinado } from "./watchlist-matches";
import type { ApiRule, MatchItem } from "./watchlist-rule-types";

/**
 * Tope de `limit` en `GET /watchlist/rules/{id}/matches`. La API devuelve lo
 * más reciente y la pantalla lo ordena por plazo: con pocos, lo que vence antes
 * se quedaba fuera de la lista.
 */
export const MAX_POR_REGLA = 200;

/** Reglas que se piden a la vez. La API calcula tres de una cuenta, deja veinte en espera
 * y rechaza el resto (`api/cupo_busqueda.py`): de cinco en cinco caben cuatro pestañas. */
const POR_TANDA = 5;

export interface Resultados {
  items: ResultadoCombinado[];
  /** Reglas que no respondieron cuando otras sí: la lista es parcial. */
  sinRespuesta: number;
  /** Alguna regla trae más de `MAX_POR_REGLA`: faltan las más antiguas. */
  recortada: boolean;
}

/**
 * Las coincidencias de todas las reglas activas, juntas y sin repetir.
 *
 * Un fallo ya no se convierte en lista vacía: con todas las reglas caídas la
 * consulta falla (y la pantalla lo dice), y con alguna caída devuelve lo que
 * respondió más `sinRespuesta`, para avisar de que la lista es parcial. Antes
 * cada error era `[]` y la pantalla decía «Ninguna licitación coincide con tus
 * reglas activas».
 */
export function useResultadosCombinados(activeRules: ApiRule[], organizationId: OrganizacionActiva) {
  return useQuery<Resultados>({
    queryKey: watchlistKeys.combined(organizationId, activeRules.map((r) => r.id).join(",")),
    enabled: activeRules.length > 0,
    meta: META_ERROR_EN_LINEA,
    queryFn: async ({ signal }) => {
      // La regla se busca en la organización de la petición: sin ella, una
      // regla del equipo respondía 404.
      const pedir = (rule: ApiRule) =>
        fetchWithAuth<{ items?: MatchItem[]; total?: number }>(
          conOrganizacion(`/api/v1/watchlist/rules/${rule.id}/matches`, organizationId, {
            limit: String(MAX_POR_REGLA),
          }),
          { signal },
        ).then(({ items = [], total = 0 }) => ({ regla: rule.id, items, total }));
      const perRule: PromiseSettledResult<Awaited<ReturnType<typeof pedir>>>[] = [];
      for (let i = 0; i < activeRules.length; i += POR_TANDA) {
        perRule.push(...(await Promise.allSettled(activeRules.slice(i, i + POR_TANDA).map(pedir))));
      }
      const respondidas = perRule.flatMap((r) => (r.status === "fulfilled" ? [r.value] : []));
      const fallo = perRule.find((r): r is PromiseRejectedResult => r.status === "rejected");
      if (fallo && respondidas.length === 0) throw fallo.reason;
      return {
        items: dedupeMatches(
          respondidas.map((r) => r.items),
          respondidas.map((r) => r.regla),
        ),
        sinRespuesta: perRule.length - respondidas.length,
        recortada: respondidas.some((r) => r.total > r.items.length),
      };
    },
  });
}
