/** El fichero que se exporta: las columnas que se ven en la tabla, en su orden. Funciones puras, sin React. */
import { csvDe, fechaCsv, type ColumnaCsv } from "../csv";
import { MAGNITUD } from "./catalogo";
import type { Unidad } from "./columna";
import type { Estado } from "./estado";
import { esDimension, SIN_DATO, type Columna, type Fila } from "./filtros";
import type { RotuloValor } from "./orden";
import { NOMBRE_COLUMNA } from "./titular";

/** La unidad va en la cabecera: en la celda, la hoja de cálculo no leería un número. */
const EN_LA_CABECERA: Partial<Record<Unidad, string>> = { euros: " (€)", pct: " (%)", meses: " (meses)" };

function columnaCsv(columna: Columna, rotulo: RotuloValor): ColumnaCsv<Fila> {
  const nombre = NOMBRE_COLUMNA[columna];
  if (esDimension(columna)) {
    return [
      nombre,
      ({ valores }) =>
        valores[columna].flatMap((valor) => (valor === SIN_DATO ? [] : rotulo(columna, valor))).join(" · "),
    ];
  }
  const { lee, intervalo, sinCifra, unidad } = MAGNITUD[columna];
  return [
    `${nombre}${EN_LA_CABECERA[unidad] ?? ""}`,
    ({ lic }) => {
      const leida = lee(lic);
      return intervalo?.(lic) ?? (typeof leida === "string" ? fechaCsv(leida) : (leida ?? sinCifra?.(lic)));
    },
  ];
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
