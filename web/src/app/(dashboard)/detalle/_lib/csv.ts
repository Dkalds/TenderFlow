/** El CSV que se arma en el navegador con las filas que se están viendo. Funciones puras, sin React. */
import type { LicitacionSummary } from "@/lib/api-types";
import { estadoLabel } from "@/lib/estados";
import { neutralizarFormula } from "@/lib/neutralizar-formula";
import { nombreTecnologia } from "@/lib/tecnologias";
import { diaISO, formatHoraMinuto, tieneHora, ZONA_ES } from "@/lib/utils";

export type LicitacionParaCsv = LicitacionSummary & { score?: number | null };

/** Una columna del fichero: su rótulo y qué lleva en cada fila. */
export type ColumnaCsv<T> = readonly [string, (fila: T) => string | number | null | undefined];

/** El día y, si se publicó, la hora, en Madrid y como los entiende una hoja de cálculo. */
export const fechaCsv = (valor: string | null | undefined) =>
  valor && tieneHora(valor)
    ? `${diaISO(new Date(valor))} ${formatHoraMinuto(valor, "es-ES", ZONA_ES)}`
    : valor?.slice(0, 10);

/** Las columnas del fichero, con los nombres y los valores que se leen en pantalla. */
const COLUMNAS: readonly ColumnaCsv<LicitacionParaCsv>[] = [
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
 * como columnas y como números.
 */
export function csvDe<T>(rows: readonly T[], columnas: readonly ColumnaCsv<T>[]): string {
  return [
    columnas.map(([rotulo]) => rotulo).join(";"),
    ...rows.map((row) =>
      columnas
        .map(([, valorDe]) => {
          const valor = valorDe(row);
          const texto = typeof valor === "string" ? neutralizarFormula(valor) : String(valor ?? "").replace(".", ",");
          return /[";\r\n]/.test(texto) ? `"${texto.replace(/"/g, '""')}"` : texto;
        })
        .join(";"),
    ),
  ].join("\n");
}

export const buildCsv = (rows: LicitacionParaCsv[]): string => csvDe(rows, COLUMNAS);
