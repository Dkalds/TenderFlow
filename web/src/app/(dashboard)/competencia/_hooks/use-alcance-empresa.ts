"use client";

/**
 * De qué habla el análisis de una empresa: el periodo elegido, el ámbito que se le aplica
 * y la consulta que sale de los dos, para el perfil y para la lista de contratos.
 *
 * Los dos viajan en la URL. `?alcance=historico` deja fuera el ámbito entero y las fechas:
 * es todo lo que ha ganado la empresa, y así la enlaza la pestaña Empresas.
 *
 * `?enfoque=` son las tecnologías que se miraban en Competidores. Va aparte de las del
 * ámbito porque esas las heredan las demás pantallas.
 */

import { useMemo } from "react";
import { parseAsArrayOf, parseAsString, parseAsStringLiteral, useQueryState } from "nuqs";

import { useFilters } from "@/lib/filters";

import { type ClavePeriodo, opcionesDePeriodo, periodoDe, periodoInicial } from "../_lib/analisis";
import { TODO_EL_MERCADO } from "../_lib/resumen-empresa";

const ALCANCES = ["historico"] as const;
const SIN_ENFOQUE: string[] = [];

export function useAlcanceEmpresa(ids: readonly number[]) {
  const { rango, ccaas, tecnologias: delAmbito, importeMin } = useFilters();
  const [alcance, setAlcance] = useQueryState("alcance", parseAsStringLiteral(ALCANCES));
  const [pedido, setPedido] = useQueryState("periodo");
  const [pedidas, setPedidas] = useQueryState("enfoque", parseAsArrayOf(parseAsString).withDefault(SIN_ENFOQUE));

  const historico = alcance === "historico";
  // Si el ámbito cambia y ya no las incluye, manda el ámbito. El mercado entero no acota nada.
  const enfoque =
    !historico &&
    !pedidas.includes(TODO_EL_MERCADO) &&
    (!delAmbito.length || pedidas.every((t) => delAmbito.includes(t)))
      ? pedidas
      : SIN_ENFOQUE;
  const tecnologias = enfoque.length ? enfoque : delAmbito;
  const conFechas = Boolean(rango.desde || rango.hasta);
  const filtrado = ccaas.length > 0 || tecnologias.length > 0 || importeMin != null;
  const opciones = opcionesDePeriodo({ conFechas, conFiltros: conFechas || filtrado || historico });
  const inicial = periodoInicial(conFechas);
  // Un enlace guardado puede traer un año que ya no se ofrece.
  const clave = historico
    ? "historico"
    : (opciones.find(({ value }) => value === pedido && value !== "historico")?.value ?? inicial);
  const periodo = periodoDe(clave, { rango, filtrado });

  const fechas = new URLSearchParams(periodo.params).toString();
  const scopeQuery = useMemo(() => {
    const params = new URLSearchParams();
    if (ids.length > 1) params.set("empresa_ids", ids.join(","));
    if (historico) return params.toString();
    if (ccaas.length) params.set("ccaa", ccaas.join(","));
    if (tecnologias.length) params.set("tecnologia", tecnologias.join(","));
    if (importeMin != null) params.set("importe_min", String(importeMin));
    for (const [clave, valor] of new URLSearchParams(fechas)) params.set(clave, valor);
    return params.toString();
  }, [ids, historico, ccaas, tecnologias, importeMin, fechas]);

  return {
    clave,
    periodo,
    opciones,
    historico,
    /** Las cifras son solo las de los contratos que entran en los filtros del ámbito. */
    filtrado: filtrado && !historico,
    /** Las tecnologías que se traen de Competidores; vacío si solo cuenta el ámbito. */
    enfoque,
    /** Lo que se miraba allí, cuente aquí o no: para volver a lo mismo. */
    pedidas,
    quitarEnfoque: () => void setPedidas(null),
    /** Hay filtros del ámbito que cuentan, además del enfoque. */
    conAmbito: !historico && (ccaas.length > 0 || importeMin != null || (!enfoque.length && delAmbito.length > 0)),
    scopeQuery,
    /** Las que se aplican, para lo que no sale del perfil. */
    tecnologia: historico || !tecnologias.length ? undefined : tecnologias.join(","),
    elegir: (siguiente: ClavePeriodo) => {
      void setAlcance(siguiente === "historico" ? "historico" : null);
      void setPedido(siguiente === "historico" || siguiente === inicial ? null : siguiente);
    },
  };
}

export type AlcanceEmpresa = ReturnType<typeof useAlcanceEmpresa>;
