/** El fichero que se exporta: las columnas que se ven en la tabla, en su orden. Funciones puras, sin React. */
import { csvDe, fechaCsv, type ColumnaCsv } from "../csv";
import type { Estado } from "./estado";
import { esDimension, SIN_DATO, type Columna, type Fila } from "./filtros";
import type { RotuloValor } from "./orden";
import { NOMBRE_COLUMNA } from "./titular";

function columnaCsv(columna: Columna, rotulo: RotuloValor): ColumnaCsv<Fila> {
  if (esDimension(columna)) {
    return [
      NOMBRE_COLUMNA[columna],
      ({ valores }) =>
        valores[columna].flatMap((valor) => (valor === SIN_DATO ? [] : rotulo(columna, valor))).join(" · "),
    ];
  }
  switch (columna) {
    case "importe":
      return ["Importe (€)", ({ lic }) => lic.importe];
    case "cierre":
      return [NOMBRE_COLUMNA.cierre, ({ lic }) => fechaCsv(lic.fecha_limite)];
    case "publicacion":
      return [NOMBRE_COLUMNA.publicacion, ({ lic }) => fechaCsv(lic.fecha_publicacion)];
    default:
      return [NOMBRE_COLUMNA[columna], ({ lic }) => lic.score];
  }
}

/** Lo que se lee bajo el título cuando no tiene su columna. */
const BAJO_EL_TITULO: readonly Columna[] = ["organo", "tipo"];

export function csvDeLista(filas: readonly Fila[], { columnas, grupo }: Estado, rotulo: RotuloValor): string {
  const columna = (cual: Columna) => columnaCsv(cual, rotulo);
  return csvDe(filas, [
    ["Expediente", ({ lic, id }) => lic.expediente ?? id],
    ["Título", ({ lic }) => lic.titulo],
    ...BAJO_EL_TITULO.filter((cual) => !columnas.includes(cual)).map(columna),
    ...columnas.map(columna),
    // El grupo también se ve, en los encabezados.
    ...(grupo && ![...BAJO_EL_TITULO, ...columnas].includes(grupo) ? [columna(grupo)] : []),
    // El de la API: cruza este fichero con sus otras exportaciones.
    ["Identificador", ({ id }) => id],
  ]);
}
