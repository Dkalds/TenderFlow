/**
 * Las columnas de la tabla, sus anchos y los órdenes que ofrece la barra.
 *
 * `table-layout: fixed` + `<colgroup>`: la rejilla del diseño sin renunciar a
 * una `<table>` real, que es lo que un lector de pantalla necesita para
 * anunciar «columna Importe, fila 4 de 25».
 *
 * La celda «Licitación» reúne título, órgano, CCAA, procedimiento, expediente,
 * CPV y publicación: los que no tienen cabecera se ordenan desde «Ordenar por»
 * (`ORDENES`).
 *
 * Vive aparte porque la usan cabecera, colgroup, filas y barra: si cada una
 * llevara su propia copia, un ancho cambiado en un sitio descuadraría la tabla
 * en otro.
 */
export interface DetalleColumna {
  key: string;
  label: string;
  /**
   * Ancho del `<col>` como clase literal, no como `style`: la tabla se pinta en
   * servidor y una CSP sin `'unsafe-inline'` bloquea ese atributo (C2.8).
   */
  ancho: string;
  align?: "right";
}

export const COLUMNS: DetalleColumna[] = [
  { key: "select", label: "", ancho: "w-[42px]" },
  // El punto de «nueva» y la estrella de seguimiento, en una sola columna.
  { key: "marcas", label: "", ancho: "w-[44px]" },
  { key: "titulo", label: "Licitación", ancho: "w-auto" },
  { key: "tecnologia", label: "Tecnología", ancho: "w-[124px]" },
  // Con la ficha al lado lleva también el plazo: «Vencida hace 15 d» mide 109 px.
  { key: "importe", label: "Importe", ancho: "w-[126px]", align: "right" },
  { key: "fecha_limite", label: "Fecha límite", ancho: "w-[128px]" },
  { key: "estado", label: "Estado", ancho: "w-[108px]" },
  { key: "score", label: "Score", ancho: "w-[92px]", align: "right" },
];

/** Las que ceden su sitio cuando el inspector está al lado: ese dato lo enseña la ficha. */
const FUERA_CON_FICHA = new Set(["tecnologia", "fecha_limite", "estado"]);

const COLUMNAS_CON_FICHA = COLUMNS.filter((columna) => !FUERA_CON_FICHA.has(columna.key));

/** Las columnas que se pintan; con la ficha al lado, tres de dato y el plazo bajo el importe. */
export function columnasDe(conFicha: boolean): DetalleColumna[] {
  return conFicha ? COLUMNAS_CON_FICHA : COLUMNS;
}

/**
 * Todo lo que se puede ordenar, tenga columna propia o no. El nombre es el de
 * la cabecera cuando la hay. Qué se ordena en servidor lo decide `SERVER_SORT`.
 */
export const ORDENES: { key: string; label: string }[] = [
  { key: "fecha_publicacion", label: "Publicación" },
  { key: "fecha_limite", label: "Fecha límite" },
  { key: "importe", label: "Importe" },
  { key: "score", label: "Score" },
  { key: "titulo", label: "Título" },
  { key: "organo_contratacion", label: "Órgano" },
  { key: "estado", label: "Estado" },
  { key: "procedimiento", label: "Procedimiento" },
  { key: "ccaa", label: "CCAA" },
  { key: "cpv", label: "CPV" },
  { key: "tecnologia", label: "Tecnología" },
  { key: "id_externo", label: "Expediente" },
];

/**
 * Suma de anchos fijos más ~230 px de «Licitación»: por debajo la tabla se
 * desplaza en horizontal en vez de apretar el título hasta no leerse. Clase
 * literal por lo mismo que `ancho`.
 */
export const ANCHO_MINIMO_TABLA = "md:min-w-[894px]";

export const SHORTCUTS = [
  { key: "J K", label: "recorrer" },
  { key: "⏎", label: "abrir ficha" },
  { key: "S", label: "favorito" },
  { key: "Esc", label: "cerrar" },
];
