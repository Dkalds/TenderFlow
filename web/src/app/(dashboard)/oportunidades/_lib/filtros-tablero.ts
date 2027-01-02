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

/**
 * Las opciones de plazo, con el rótulo que ve quien filtra. El plazo es el de
 * presentación y el servidor solo lo cuenta en oportunidades abiertas y sin
 * presentar (lo dice la pista del tablero cuando el filtro está puesto).
 */
export const PLAZOS: { value: FiltrosTablero["plazo"]; label: string }[] = [
  { value: "todos", label: "Cualquier plazo" },
  { value: "vencido", label: "Plazo vencido" },
  { value: "7d", label: "Vence en 7 días" },
  { value: "14d", label: "Vence en 14 días" },
  { value: "30d", label: "Vence en 30 días" },
];

/** La próxima acción, con la misma regla que el plazo: abiertas y sin presentar. */
export const ACCIONES: { value: FiltrosTablero["accion"]; label: string }[] = [
  { value: "todas", label: "Cualquier acción" },
  { value: "sin_accion", label: "Sin próxima acción" },
  { value: "vencida", label: "Acción vencida" },
];

/** Las que Dirección no puede sumar: las mismas que sus dos cifras, la de abiertas y la de presentadas. */
export const IMPORTES: { value: FiltrosTablero["importe"]; label: string }[] = [
  { value: "todos", label: "Cualquier importe" },
  { value: "sin_importe", label: "Sin importe comparable" },
  { value: "presentadas_sin_importe", label: "Presentadas sin importe" },
];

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
  return {
    etiqueta: ES_ID.test(etiqueta) ? etiqueta : FILTROS_VACIOS.etiqueta,
    responsable: responsable === SIN_RESPONSABLE || ES_ID.test(responsable) ? responsable : FILTROS_VACIOS.responsable,
    plazo: PLAZOS.find((opcion) => opcion.value === params.get("plazo"))?.value ?? FILTROS_VACIOS.plazo,
    accion: ACCIONES.find((opcion) => opcion.value === params.get("accion"))?.value ?? FILTROS_VACIOS.accion,
    importe: IMPORTES.find((opcion) => opcion.value === params.get("importe"))?.value ?? FILTROS_VACIOS.importe,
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
