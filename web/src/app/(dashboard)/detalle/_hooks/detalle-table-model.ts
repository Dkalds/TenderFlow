/**
 * Modelo de la tabla de Detalle: tipos y funciones puras, sin React.
 *
 * `detalle/page.tsx` pasaba de las 1.000 líneas y toda su lógica —parámetros de
 * consulta, mezcla de scoring, ciclo de orden, selección, ventana de paginación,
 * CSV— vivía dentro del componente. Testearla exigía montar la página entera:
 * lento, frágil y dependiente de trece componentes de UI que no aportan nada a
 * lo que se quiere verificar. Aquí quedan las funciones puras; los hooks que
 * les añaden estado están en `use-detalle-table.ts`.
 *
 * Nada de esto llama a la red: recibe lo ya descargado. Eso mantiene el
 * invariante de `web/` —los datos vienen de `api/` por HTTP— y hace que el test
 * no necesite servidor.
 */

import type { PaginationState, RowSelectionState, SortingState } from "@tanstack/react-table";
import type { LicitacionSummary, Schemas } from "@/lib/api-types";
import { estadoLabel } from "@/lib/estados";
import { neutralizarFormula } from "@/lib/neutralizar-formula";
import { nombreTecnologia } from "@/lib/tecnologias";
import { diaISO, formatHoraMinuto, tieneHora, ZONA_ES } from "@/lib/utils";

export const PAGE_SIZE = 25;

/**
 * Columnas que el backend sabe ordenar, y el valor de `sort` que espera.
 *
 * `GET /licitaciones/cursor` rechaza con 422 cualquier otro. Las tres de aquí
 * se ordenan en servidor sobre el total; el resto se ordena en cliente sobre la
 * página cargada, y la tabla lo dice en vez de fingir un orden global.
 */
export const SERVER_SORT: Record<string, string> = {
  titulo: "titulo",
  importe: "importe",
  fecha_publicacion: "fecha_publicacion",
};

/** Una oportunidad de `GET /analytics/scoring`; la respuesta, con su forma del esquema. */
export type ScoringItem = Schemas["ScoredOpportunity"];
export type ScoringResponse = Schemas["ScoringResult"];

/** La query de `GET /analytics/scoring?ids=`, con la organización activa si se sabe. */
export function parametrosScoring(ids: readonly string[], organizationId: number | null | undefined): URLSearchParams {
  const params = new URLSearchParams({ ids: ids.join(",") });
  if (organizationId != null) params.set("organization_id", String(organizationId));
  return params;
}

export interface MergedRow extends LicitacionSummary {
  score?: number;
  band?: string;
  desglose?: Record<string, number>;
  isNew?: boolean;
}

/**
 * Query string de `GET /licitaciones/cursor` para la página y el orden actuales.
 *
 * El listado por offset (`GET /licitaciones`) se retira (RFC 2026-09-06); el
 * cursor acepta los mismos filtros y los mismos seis valores de `sort`. La
 * página ya no es un `offset`: es el `cursor` que devolvió la anterior
 * (`null` en la primera).
 *
 * `with_total` sólo va en la primera página. Es un `COUNT(*)` con los mismos
 * filtros sobre el histórico entero, y se pedía en todas: pasar de página
 * volvía a contar lo que ya se sabía. La API pide hacerlo sólo en la primera
 * (`api/routes/licitaciones/listado.py`, `with_total`); las siguientes
 * reutilizan el total de su conjunto (`conTotalConocido`), porque el pie sigue
 * diciendo «de N» en todas.
 *
 * El prefijo `-` invierte el sentido por defecto de cada columna: para fecha el
 * default es descendente y para importe/título ascendente. Una columna que el
 * backend no sabe ordenar no añade `sort` — se ordenará en cliente.
 */
export function buildQueryParams({
  filterParams,
  pagination,
  sorting,
  cursor = null,
}: {
  filterParams: Record<string, string>;
  pagination: PaginationState;
  sorting: SortingState;
  cursor?: string | null;
}): Record<string, string> {
  const params: Record<string, string> = {
    ...filterParams,
    limit: String(pagination.pageSize),
  };
  if (cursor) params.cursor = cursor;
  else params.with_total = "true";
  const active = sorting[0];
  const serverKey = active ? SERVER_SORT[active.id] : undefined;
  if (active && serverKey) {
    const defaultIsDesc = serverKey === "fecha_publicacion";
    params.sort = active.desc === defaultIsDesc ? serverKey : `-${serverKey}`;
  }
  return params;
}

/** Total de un conjunto de filtros y orden, aprendido de su primera página. */
export interface TotalConocido {
  conjunto: string;
  total: number;
}

/**
 * Identidad del conjunto que cuenta el total: filtros, orden y tamaño de
 * página. Todo lo que `buildQueryParams` manda salvo la página en sí (`cursor`)
 * y la petición del total, que es justo lo que cambia de una página a otra del
 * mismo conjunto.
 */
export function conjuntoDelListado(queryParams: Record<string, string>): string {
  const { cursor: _cursor, with_total: _withTotal, ...conjunto } = queryParams;
  return JSON.stringify(Object.entries(conjunto).sort(([a], [b]) => a.localeCompare(b)));
}

/**
 * La página con su `total`: el que trae (primera página) o el aprendido de la
 * primera página de su mismo conjunto.
 *
 * Un total de otro conjunto sólo se pinta sobre datos de relleno
 * (`placeholderData`): mientras llega la primera página de un filtro nuevo se
 * sigue enseñando la página anterior, y su «de N» es el de entonces, como
 * antes. Sobre una respuesta real de otro conjunto no se inventa: sin total
 * conocido la página sale sin él.
 */
export function conTotalConocido<P extends { total?: number | null }>(
  pagina: P | undefined,
  conjunto: string,
  conocido: TotalConocido | null,
  esRelleno: boolean,
): P | undefined {
  if (!pagina || pagina.total != null || !conocido) return pagina;
  if (conocido.conjunto !== conjunto && !esRelleno) return pagina;
  return { ...pagina, total: conocido.total };
}

/** Índice `id_externo → score` de la respuesta de scoring. */
export function buildScoreMap(
  scoring: Pick<ScoringResponse, "opportunities"> | undefined | null,
): Map<string, ScoringItem> {
  const map = new Map<string, ScoringItem>();
  for (const item of scoring?.opportunities ?? []) map.set(item.id_externo, item);
  return map;
}

/**
 * Filas de la página con su score y la marca de «nueva», ordenadas en cliente
 * solo si la columna activa no la sabe ordenar el backend.
 */
export function mergeRows({
  items,
  scoreMap,
  lastViewed,
  activeSort,
}: {
  items: LicitacionSummary[];
  scoreMap: Map<string, ScoringItem>;
  lastViewed: number;
  activeSort?: SortingState[number];
}): MergedRow[] {
  const rows: MergedRow[] = items.map((row) => {
    const scored = scoreMap.get(row.id_externo);
    const published = row.fecha_publicacion ? new Date(row.fecha_publicacion).getTime() : 0;
    return {
      ...row,
      score: scored?.score,
      band: scored?.band,
      desglose: scored?.desglose,
      isNew: published > lastViewed,
    };
  });

  if (!activeSort || SERVER_SORT[activeSort.id]) return rows;

  const key = activeSort.id as keyof MergedRow;
  return rows.sort((a, b) => {
    const left = a[key];
    const right = b[key];
    if (left == null && right == null) return 0;
    if (left == null) return 1;
    if (right == null) return -1;
    const compared =
      typeof left === "number" && typeof right === "number"
        ? left - right
        : String(left).localeCompare(String(right), "es", { sensitivity: "base" });
    return activeSort.desc ? -compared : compared;
  });
}

/** ¿El orden activo es de cliente (sobre la página cargada) y no global? */
export function isClientSorted(sorting: SortingState): boolean {
  const active = sorting[0];
  return Boolean(active && !SERVER_SORT[active.id]);
}

/** Ciclo de la cabecera: asc → desc → sin orden. */
export function nextSorting(current: SortingState, columnId: string): SortingState {
  const active = current[0];
  if (!active || active.id !== columnId) return [{ id: columnId, desc: false }];
  if (!active.desc) return [{ id: columnId, desc: true }];
  return [];
}

/** Alterna una fila en la selección (ausencia = no seleccionada). */
export function toggleRowSelection(current: RowSelectionState, id: string): RowSelectionState {
  const next = { ...current };
  if (next[id]) delete next[id];
  else next[id] = true;
  return next;
}

/** Marca o desmarca de golpe las filas de la página visible. */
export function toggleAllPageSelection(
  current: RowSelectionState,
  rows: MergedRow[],
  allSelected: boolean,
): RowSelectionState {
  const next = { ...current };
  for (const row of rows) {
    if (allSelected) delete next[row.id_externo];
    else next[row.id_externo] = true;
  }
  return next;
}

/**
 * Ventana de ±2 páginas alrededor de la actual, recortada a los extremos.
 *
 * `alcanzables` es cuántas páginas tienen ya cursor conocido: con paginación
 * por cursor sólo se puede saltar a una página ya visitada o a la siguiente,
 * así que la ventana no ofrece números a los que no se puede ir.
 */
export function pageWindowFor(pageIndex: number, totalPages: number, alcanzables: number = totalPages): number[] {
  const pages: number[] = [];
  const start = Math.max(0, pageIndex - 2);
  const end = Math.min(totalPages - 1, alcanzables - 1, pageIndex + 2);
  for (let index = start; index <= end; index += 1) pages.push(index);
  return pages;
}

export type LicitacionParaCsv = LicitacionSummary & { score?: number | null };

/** El día y, si se publicó, la hora, en Madrid y como los entiende una hoja de cálculo. */
const fechaCsv = (valor: string | null | undefined) =>
  valor && tieneHora(valor)
    ? `${diaISO(new Date(valor))} ${formatHoraMinuto(valor, "es-ES", ZONA_ES)}`
    : valor?.slice(0, 10);

/** Las columnas del fichero, con los nombres y los valores que se leen en pantalla. */
const COLUMNAS_CSV: readonly (readonly [string, (row: LicitacionParaCsv) => string | number | null | undefined])[] = [
  ["Expediente", (row) => row.expediente ?? row.id_externo],
  ["Título", (row) => row.titulo],
  ["Órgano de contratación", (row) => row.organo_contratacion],
  ["Importe (€)", (row) => row.importe],
  ["Estado", (row) => estadoLabel(row.estado)],
  ["Publicación", (row) => fechaCsv(row.fecha_publicacion)],
  ["Comunidad", (row) => row.ccaa],
  ["CPV", (row) => row.cpv],
  ["Tecnología", (row) => nombreTecnologia(row.tecnologia)],
  ["Fecha límite", (row) => fechaCsv(row.fecha_limite)],
  ["Score", (row) => row.score],
  // El de la API: cruza este fichero con sus otras exportaciones.
  ["Identificador", (row) => row.id_externo],
];

/**
 * CSV de las filas exportadas, con comillas escapadas al estilo RFC 4180 y los
 * textos neutralizados como fórmula: el título, el órgano y el resto son texto
 * de terceros (PLACSP/TED) y Excel ejecutaría un `=HYPERLINK(…)` al abrirlo.
 * Solo los `string`: un número negativo es un número, no una fórmula.
 *
 * Punto y coma como separador y coma decimal: es lo que Excel en español lee
 * como columnas y como números. No usa `csvBlob` de `lib/export` porque este
 * módulo corre también en el prefetch de servidor y aquél arrastra Sonner.
 */
export function buildCsv(rows: LicitacionParaCsv[]): string {
  return [
    COLUMNAS_CSV.map(([rotulo]) => rotulo).join(";"),
    ...rows.map((row) =>
      COLUMNAS_CSV.map(([, valorDe]) => {
        const valor = valorDe(row);
        const texto = typeof valor === "string" ? neutralizarFormula(valor) : String(valor ?? "").replace(".", ",");
        return /[";\r\n]/.test(texto) ? `"${texto.replace(/"/g, '""')}"` : texto;
      }).join(";"),
    ),
  ].join("\n");
}

/** `id_externo` de las filas visibles — es lo que se pide al endpoint de scoring. */
export function pageIdsOf(items: LicitacionSummary[] | undefined): string[] {
  return (items ?? []).map((row) => row.id_externo).filter(Boolean);
}

/** Número de páginas para un total dado (nunca menos de una). */
export function totalPagesFor(total: number, pageSize: number): number {
  return Math.max(1, Math.ceil(total / pageSize));
}
