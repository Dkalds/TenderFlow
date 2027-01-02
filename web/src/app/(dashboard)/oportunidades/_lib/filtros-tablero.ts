/**
 * Los filtros del tablero y su traducción a `GET /pursuits` (CU-28).
 *
 * Se filtra **en servidor**. El tablero pedía la página por defecto —cincuenta—
 * y filtraba esas cincuenta en el navegador: la oportunidad que no había
 * llegado no aparecía por mucho que se buscara. Ahora cada control es un
 * parámetro del listado y el `total` que responde es el del conjunto filtrado.
 *
 * Todos menos el texto viven en la URL (`filtrosDeUrl`, `escribirFiltros`): un
 * tablero acotado se comparte, sobrevive a la recarga y se puede enlazar. Es lo
 * que hace que cada cifra de Dirección › Carga abra las oportunidades que
 * cuenta (`enlaceTablero`).
 */
import { TODAS_LAS_ETIQUETAS } from "@/components/etiquetas/filtro-etiqueta";
import type { PursuitAccion, PursuitFilters, PursuitPlazo } from "@/hooks/use-pursuits";

/** Valor del selector de responsable que no filtra. */
export const TODOS_LOS_RESPONSABLES = "todos";
/** Valor del selector de responsable para las que no tienen a nadie asignado. */
export const SIN_RESPONSABLE = "ninguno";

/**
 * Cuántas oportunidades pide el tablero. Doscientas caben en seis columnas y
 * son las que acepta de una vez `POST /etiquetas/por-objeto`, que pinta los
 * chips de cada tarjeta. Por encima, el tablero dice que es parcial y pide
 * acotar con los filtros, en vez de contar como «todas» las que caben.
 */
export const TOPE_TABLERO = 200;

export interface FiltrosTablero {
  q: string;
  /** Id de la etiqueta, o `TODAS_LAS_ETIQUETAS`. */
  etiqueta: string;
  /** Id del responsable, `SIN_RESPONSABLE` o `TODOS_LOS_RESPONSABLES`. */
  responsable: string;
  plazo: PursuitPlazo | "todos";
  accion: PursuitAccion | "todas";
  importe: "todos" | "sin_importe" | "presentadas_sin_importe";
}

/** Los que se escriben en la URL. El texto no: es lo que se está tecleando. */
export type FiltrosEnUrl = Omit<FiltrosTablero, "q">;

export const FILTROS_VACIOS: FiltrosTablero = {
  q: "",
  etiqueta: TODAS_LAS_ETIQUETAS,
  responsable: TODOS_LOS_RESPONSABLES,
  plazo: "todos",
  accion: "todas",
  importe: "todos",
};

/*
 * Los valores de cada desplegable; el primero no filtra. Sus rótulos viven en `tablero-filtros.tsx`, que
 * se descarga al abrir la capa: aquí entrarían en la primera carga del tablero.
 */

/**
 * El plazo es el de presentación y el servidor solo lo cuenta en oportunidades
 * abiertas y sin presentar (lo dice la pista del tablero cuando está puesto).
 */
export const PLAZOS: FiltrosTablero["plazo"][] = ["todos", "vencido", "7d", "14d", "30d"];

/** La próxima acción, con la misma regla que el plazo: abiertas y sin presentar. */
export const ACCIONES: FiltrosTablero["accion"][] = ["todas", "sin_accion", "vencida"];

/** Las que Dirección no puede sumar: las mismas que sus dos cifras, la de abiertas y la de presentadas. */
export const IMPORTES: FiltrosTablero["importe"][] = ["todos", "sin_importe", "presentadas_sin_importe"];

/** Cuántos filtros están puestos. */
export function cuantosFiltros({ q, ...resto }: FiltrosTablero): number {
  const claves = Object.keys(resto) as (keyof FiltrosEnUrl)[];
  return (q.trim() ? 1 : 0) + claves.filter((clave) => resto[clave] !== FILTROS_VACIOS[clave]).length;
}

export function hayFiltros(filtros: FiltrosTablero): boolean {
  return cuantosFiltros(filtros) > 0;
}

/** Los parámetros de `GET /pursuits` para estos filtros. Lo que no filtra no viaja. */
export function consultaDelTablero(filtros: FiltrosTablero): PursuitFilters {
  const consulta: PursuitFilters = { limit: TOPE_TABLERO };
  const texto = filtros.q.trim();
  if (texto) consulta.q = texto;
  if (filtros.etiqueta !== TODAS_LAS_ETIQUETAS) consulta.etiqueta = Number(filtros.etiqueta);
  if (filtros.responsable === SIN_RESPONSABLE) consulta.sin_responsable = true;
  else if (filtros.responsable !== TODOS_LOS_RESPONSABLES) {
    consulta.responsible_user_id = Number(filtros.responsable);
  }
  if (filtros.plazo !== "todos") consulta.plazo = filtros.plazo;
  if (filtros.accion !== "todas") consulta.accion = filtros.accion;
  if (filtros.importe !== "todos") consulta.sin_importe = true;
  if (filtros.importe === "presentadas_sin_importe") consulta.status = "submitted";
  return consulta;
}

const ES_ID = /^[1-9]\d*$/;

/** Los filtros que dice la URL. Un valor que no existe no filtra. */
export function filtrosDeUrl(params: Pick<URLSearchParams, "get">): FiltrosEnUrl {
  const etiqueta = params.get("etiqueta") ?? "";
  const responsable = params.get("responsable") ?? "";
  const unoDe = <T extends string>(valores: T[], clave: string): T =>
    valores.find((valor) => valor === params.get(clave)) ?? valores[0];
  return {
    etiqueta: ES_ID.test(etiqueta) ? etiqueta : FILTROS_VACIOS.etiqueta,
    responsable: responsable === SIN_RESPONSABLE || ES_ID.test(responsable) ? responsable : FILTROS_VACIOS.responsable,
    plazo: unoDe(PLAZOS, "plazo"),
    accion: unoDe(ACCIONES, "accion"),
    importe: unoDe(IMPORTES, "importe"),
  };
}

/** Escribe `cambio` en `query`; lo que no filtra se quita, y la URL queda corta. */
export function escribirFiltros(query: URLSearchParams, cambio: Partial<FiltrosEnUrl>): URLSearchParams {
  for (const [clave, valor] of Object.entries(cambio) as [keyof FiltrosEnUrl, string][]) {
    if (valor === FILTROS_VACIOS[clave]) query.delete(clave);
    else query.set(clave, valor);
  }
  return query;
}

/** El tablero abierto con estos filtros. */
export function enlaceTablero(filtros: Partial<FiltrosEnUrl>): string {
  const query = escribirFiltros(new URLSearchParams(), filtros).toString();
  return query ? `/oportunidades?${query}` : "/oportunidades";
}
