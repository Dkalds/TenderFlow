/**
 * Importar el histórico de ofertas (CU-59): de la hoja de la empresa a las filas que
 * revisa la API. Qué significa cada celda lo decide el servidor; aquí solo se dice qué
 * columna es cada dato.
 */
import { statusLabel } from "@/components/pursuits/pursuit-presenters";
import type { Schemas } from "@/lib/api-types";
import { etiquetaMotivo } from "@/lib/motivos-perdida";
import { formatCurrency, formatDate } from "@/lib/utils";

export type Hoja = Schemas["HojaHistorico"];
export type Revision = Schemas["RevisionHistorico"];
export type FilaRevisada = Schemas["FilaRevisada"];
export type Situacion = FilaRevisada["situacion"];
export type Resultado = NonNullable<Schemas["HistoricoIn"]["resultados"]>[string];
type Fila = Schemas["FilaHistorico"];
export type Campo = Exclude<keyof Fila, "n" | "licitacion_id">;

export const PLANTILLA = "/plantilla-historico-ofertas.csv";
/** El mismo tope que aplica la API (`shared/hoja_calculo.py`): avisar antes ahorra la subida. */
export const MAX_BYTES_HOJA = 5 * 1024 * 1024;

export const CLASE_SELECT = "border-input bg-card text-campo h-10 w-full rounded-md border px-2.5";

export const CAMPOS: ReadonlyArray<{ campo: Campo; etiqueta: string; ayuda?: string }> = [
  { campo: "expediente", etiqueta: "Número de expediente" },
  { campo: "organo", etiqueta: "Órgano de contratación" },
  { campo: "enlace", etiqueta: "Enlace", ayuda: "Vale en lugar del número de expediente." },
  { campo: "lote", etiqueta: "Lote" },
  { campo: "resultado", etiqueta: "Resultado", ayuda: "Ganada, perdida, desierta, presentada…" },
  { campo: "motivo", etiqueta: "Motivo" },
  {
    campo: "fecha_presentacion",
    etiqueta: "Fecha de presentación",
    ayuda: "Hace falta en todo lo que se llegó a presentar.",
  },
  { campo: "fecha_resultado", etiqueta: "Fecha del resultado", ayuda: "Si falta, vale la adjudicación publicada." },
  { campo: "precio_ofertado", etiqueta: "Precio ofertado, sin IVA" },
  { campo: "importe_adjudicado", etiqueta: "Importe adjudicado, sin IVA" },
];

export const RESULTADOS: ReadonlyArray<{ valor: Resultado; etiqueta: string }> = [
  { valor: "ganada", etiqueta: "La ganamos" },
  { valor: "perdida", etiqueta: "La perdimos" },
  { valor: "desierta", etiqueta: "Quedó desierta o se anuló" },
  { valor: "presentada", etiqueta: "Presentada, sin resultado todavía" },
  { valor: "no_presentada", etiqueta: "No nos presentamos" },
  { valor: "en_preparacion", etiqueta: "La estamos preparando" },
];

export type Columnas = Partial<Record<Campo, number>>;

const LISTA = new Intl.ListFormat("es");

/** «las pestañas «2023» y «2024»». */
export const nombrarPestanas = (pestanas: readonly string[]) =>
  `${pestanas.length === 1 ? "la pestaña" : "las pestañas"} ${LISTA.format(pestanas.map((nombre) => `«${nombre}»`))}`;

/** Las filas de la hoja con cada columna en su sitio y el expediente elegido de las que lo tienen. */
export function filasParaRevisar(hoja: Hoja, columnas: Columnas, elegidos: ReadonlyMap<number, string>): Fila[] {
  return hoja.filas.map(({ n, donde, celdas }) => {
    const celda = (campo: Campo) => celdas[columnas[campo] ?? -1] ?? "";
    return {
      n,
      donde,
      enlace: celda("enlace"),
      expediente: celda("expediente"),
      organo: celda("organo"),
      lote: celda("lote"),
      fecha_presentacion: celda("fecha_presentacion"),
      fecha_resultado: celda("fecha_resultado"),
      precio_ofertado: celda("precio_ofertado"),
      importe_adjudicado: celda("importe_adjudicado"),
      resultado: celda("resultado"),
      motivo: celda("motivo"),
      licitacion_id: elegidos.get(n) ?? null,
    };
  });
}

export type Grupo = "importar" | "elegir" | "dato" | "fuera" | "tienes";

const GRUPO: Record<Situacion, Grupo> = {
  crear: "importar",
  creada: "importar",
  elegir: "elegir",
  dato: "dato",
  repetida: "dato",
  sin_expediente: "fuera",
  ya_existe: "tienes",
};

const ROTULO_GRUPO: Record<Grupo, string> = {
  importar: "Se importarán",
  elegir: "Por elegir",
  dato: "Con algo que corregir",
  fuera: "No están en Outvey",
  tienes: "Ya las tienes",
};

/** Las filas repartidas por lo que va a pasar con ellas, sin los grupos vacíos. */
export function agrupar(revision: Revision): Array<{ grupo: Grupo; rotulo: string; filas: FilaRevisada[] }> {
  return (Object.keys(ROTULO_GRUPO) as Grupo[])
    .map((grupo) => ({
      grupo,
      rotulo: grupo === "importar" && revision.confirmada ? "Importadas" : ROTULO_GRUPO[grupo],
      filas: revision.filas.filter((fila) => GRUPO[fila.situacion] === grupo),
    }))
    .filter(({ filas }) => filas.length > 0);
}

/** En una línea, lo que queda escrito en la oportunidad: fase, lote, fechas, precio y motivo. */
export function queSeImporta(fila: FilaRevisada): string {
  return [
    fila.status ? statusLabel(fila.status) : null,
    fila.lote_numero ? `lote ${fila.lote_numero}` : null,
    fila.fecha_presentacion ? `presentada el ${formatDate(fila.fecha_presentacion)}` : null,
    fila.fecha_cierre ? `resultado el ${formatDate(fila.fecha_cierre)}` : null,
    fila.precio_ofertado_eur != null ? `ofertado ${formatCurrency(fila.precio_ofertado_eur)}` : null,
    fila.importe_adjudicado_eur != null ? `adjudicado ${formatCurrency(fila.importe_adjudicado_eur)}` : null,
    fila.outcome_reason_code ? etiquetaMotivo(fila.outcome_reason_code) : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

/** Lo que se queda fuera, con las columnas de su hoja y el motivo: para corregirlo y volver a subirlo. */
export function tablaDeFuera(hoja: Hoja, revision: Revision): string[][] {
  const celdas = new Map(hoja.filas.map((fila) => [fila.n, fila.celdas]));
  return [
    ["Fila", ...hoja.cabeceras, "Por qué no se importa"],
    ...revision.filas
      .filter((fila) => !["importar", "tienes"].includes(GRUPO[fila.situacion]))
      .map((fila) => [
        fila.donde ?? String(fila.n),
        ...hoja.cabeceras.map((_, i) => celdas.get(fila.n)?.[i] ?? ""),
        fila.nota ?? ROTULO_GRUPO[GRUPO[fila.situacion]],
      ]),
  ];
}
