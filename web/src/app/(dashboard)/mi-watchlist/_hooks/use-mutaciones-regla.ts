"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { refrescarReglas } from "@/hooks/use-avisos";
import { primeraVez, registrarEvento } from "@/lib/analytics";
import { apiMutate } from "@/lib/api-client";
import { watchlistKeys } from "@/lib/query-keys";
import { conOrganizacion } from "@/lib/utils";
import {
  RULES_KEY,
  type ReglasDeLaOrganizacion,
  type useReglasDeLaOrganizacion,
} from "./use-reglas-de-la-organizacion";
import { ruleToBody } from "./use-watchlist-rules";
import type { RuleBody } from "./watchlist-rule-types";

/** Crear, cambiar y borrar una regla de la organización activa. */
export function useMutacionesRegla({
  organizationId,
  enLaOrganizacion,
}: Pick<ReturnType<typeof useReglasDeLaOrganizacion>, "organizationId" | "enLaOrganizacion">) {
  const qc = useQueryClient();
  const invalidate = () => refrescarReglas(qc);

  const crear = useMutation({
    meta: { errorTitle: "No se pudo crear la regla" },
    mutationFn: ({ body }: { body: RuleBody; ruido?: "si" | "no" }) =>
      apiMutate("POST", RULES_KEY, enLaOrganizacion(body)),
    onSuccess: (_respuesta, { ruido }) => {
      // Crear la primera regla de vigilancia es la señal de activación del
      // producto: es el momento en que alguien pasa de mirar el mercado a
      // pedirle al sistema que lo mire por él. `primeraVez` distingue esa
      // primera de las siguientes, que es lo que hace medible el embudo de
      // activación en vez de un contador de uso. Sin propiedades del contenido
      // de la regla: qué CPV o qué keyword vigila alguien no es una dimensión
      // de producto, es su estrategia comercial. F5.5: sí viaja si la vista
      // previa de esta misma regla avisó de ruido (`ruidoAvisado`).
      registrarEvento("regla_creada", {
        primera_vez: primeraVez("regla"),
        ...(ruido ? { ruido_avisado: ruido } : {}),
      });
      // Se espera a la lista: con la de antes en pantalla, el botón volvía a ofrecerse y la regla se creaba dos veces.
      return invalidate();
    },
  });
  const actualizar = useMutation({
    meta: { errorTitle: "No se pudo guardar la regla" },
    // De uno en uno y sobre la regla ya guardada: el PUT la manda entera, y dos
    // cambios seguidos se pisaban.
    scope: { id: "watchlist-regla" },
    mutationFn: ({ id, cambio }: { id: number; cambio: Partial<RuleBody> }) => {
      const regla = qc
        .getQueryData<ReglasDeLaOrganizacion>(watchlistKeys.reglasDe(organizationId))
        ?.items?.find((r) => r.id === id);
      if (!regla) throw new Error("Esta regla ya no existe.");
      return apiMutate("PUT", `${RULES_KEY}/${id}`, enLaOrganizacion(ruleToBody(regla, cambio)));
    },
    onSuccess: () => {
      // La clave de los resultados son los ids de las reglas, que no cambian al
      // editar un criterio. Crear y borrar sí la cambian: invalidarlos allí
      // volvía a pedir la regla recién borrada, y su 404 salía como fallo.
      void qc.invalidateQueries({ queryKey: watchlistKeys.combinados });
      return invalidate();
    },
  });
  const borrar = useMutation({
    meta: { errorTitle: "No se pudo borrar la regla" },
    mutationFn: (id: number) => apiMutate("DELETE", conOrganizacion(`${RULES_KEY}/${id}`, organizationId)),
    onSuccess: invalidate,
  });
  return { crear, actualizar, borrar };
}
