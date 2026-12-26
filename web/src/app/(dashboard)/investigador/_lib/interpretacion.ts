/**
 * Lo que la búsqueda entendió de la frase, dicho para quien la escribió.
 *
 * «mantenimiento SAP en Andalucía de más de 500K» se busca como «mantenimiento
 * sap» dentro de Andalucía y por encima de 500.000 €. Eso se enseña —un filtro
 * que se aplica sin decirlo es un resultado que falta sin explicación— y se
 * puede quitar, uno a uno o todos con «Buscar el texto tal cual».
 *
 * Nada de esto se calcula aquí: los filtros los decide la API y llegan en
 * `interpretacion`. Este módulo solo los pone en palabras.
 */

import { formatCurrency, formatDate } from "@/lib/utils";
import type { Filtro, Interpretacion } from "./types";

/** Un filtro entendido: qué dice, y qué dimensión se quita con su «×». */
export interface ChipFiltro {
  filtro: Filtro;
  texto: string;
}

/** «Hasta 500.000 €», «Entre … y …»: el importe de la frase, o `null`. */
function textoImporte({ importe_min: minimo, importe_max: maximo }: Interpretacion): string | null {
  if (minimo != null && maximo != null) return `Entre ${formatCurrency(minimo)} y ${formatCurrency(maximo)}`;
  if (minimo != null) return `Más de ${formatCurrency(minimo)}`;
  if (maximo != null) return `Hasta ${formatCurrency(maximo)}`;
  return null;
}

/** Una ventana de fechas en palabras, con su verbo («Publicadas», «Cierran»). */
function textoFechas(verbo: string, desde: string | null | undefined, hasta: string | null | undefined): string | null {
  if (desde && hasta) {
    return desde === hasta
      ? `${verbo} el ${formatDate(desde)}`
      : `${verbo} del ${formatDate(desde)} al ${formatDate(hasta)}`;
  }
  if (desde) return `${verbo} desde el ${formatDate(desde)}`;
  if (hasta) return `${verbo} hasta el ${formatDate(hasta)}`;
  return null;
}

/**
 * Un chip por dimensión entendida, en el orden en que se leen.
 *
 * Por dimensión y no por valor: «en Andalucía y Murcia» es un solo filtro de
 * lugar para la API, y una «×» que quitara las dos con el nombre de una
 * engañaría. El orden no es un filtro: lo enseña el selector de la lista.
 */
export function chipsDeInterpretacion(interpretacion: Interpretacion | null | undefined): ChipFiltro[] {
  if (!interpretacion) return [];
  const i = interpretacion;
  // `?? []`: una respuesta en caché de antes no trae los campos que llegaron después.
  const lista = (valores: readonly string[] | undefined) => (valores ?? []).join(" o ");
  const conRotulo = (rotulo: string, valores: string) => (valores ? `${rotulo}: ${valores}` : null);
  const candidatos: [Filtro, string | null][] = [
    ["lugar", lista([...i.ccaa, ...(i.provincia ?? [])])],
    ["importe", textoImporte(i)],
    ["en_plazo", i.en_plazo ? "En plazo" : null],
    ["solo_abiertas", i.solo_abiertas ? "Sin adjudicar" : null],
    ["publicacion", textoFechas("Publicadas", i.fecha_desde, i.fecha_hasta)],
    ["cierre", textoFechas("Cierran", i.cierre_desde, i.cierre_hasta)],
    ["procedimiento", conRotulo("Procedimiento", lista(i.procedimiento_etiquetas))],
    ["organo", conRotulo("Órgano", lista(i.organo))],
  ];
  return candidatos.flatMap(([filtro, texto]) => (texto ? [{ filtro, texto }] : []));
}

/**
 * Lo que la frase decía y no se aplicó porque el ámbito manda en esa dimensión.
 *
 * Con «Madrid» en la barra, «en Andalucía» no cambia nada; callarlo dejaba una
 * lista de Madrid como respuesta a una pregunta sobre Andalucía.
 */
export function avisoDeAmbito(interpretacion: Interpretacion | null | undefined): string | null {
  const ignorado = interpretacion?.ignorado_por_ambito ?? [];
  if (ignorado.length === 0) return null;
  const partes = [
    ignorado.includes("lugar") ? "el lugar" : null,
    ignorado.includes("publicacion") ? "las fechas" : null,
  ].filter(Boolean);
  if (partes.length === 0) return null;
  return `Tu frase también dice ${partes.join(" y ")}, pero manda el ámbito.`;
}

/**
 * Con qué palabras se buscó, si no son las que se escribieron.
 *
 * «Puedes mirar las licitaciones de mantenimiento SAP en Andalucía» se busca
 * como «mantenimiento sap»: los filtros salen de la frase y las palabras de
 * petición no se buscan. Las fichas de arriba dicen lo primero; esto, lo
 * segundo, que es lo que explica una lista vacía. `null` si coincide con lo
 * escrito o si no quedó ninguna palabra (eso ya lo dice la fuente «Solo
 * filtros»).
 */
export function textoBuscado(interpretacion: Interpretacion | null | undefined, consulta: string): string | null {
  const texto = interpretacion?.texto.trim();
  if (!texto) return null;
  const normaliza = (t: string) => t.toLocaleLowerCase("es").replace(/\s+/g, " ").trim();
  return normaliza(texto) === normaliza(consulta) ? null : texto;
}

/** La alerta que sale de una búsqueda, y lo que se queda por el camino. */
export interface AlertaDeBusqueda {
  /** «Nueva regla» de Mi Watchlist con la búsqueda ya puesta. */
  href: string;
  /** Filtros de la búsqueda que una regla no sabe guardar, en palabras. */
  sinGuardar: string[];
}

/**
 * Lleva la búsqueda a «Nueva regla» de Mi Watchlist.
 *
 * Reutiliza el `?prefill=` que ya usa la paleta («Crear regla con estos
 * filtros»): mismas claves, mismo formulario, y la vista previa de cuánto
 * avisaría antes de guardar nada. El texto casa igual que aquí —mismo criterio
 * en la base—, así que la alerta trae lo que esta lista enseña y sigue a tiempo.
 *
 * Una regla guarda una comunidad, una tecnología, un órgano y un
 * procedimiento, y no sabe de provincia, importe máximo ni ventana de cierre.
 * Lo que no cabe no se recorta en silencio: una alerta de «Andalucía» para
 * quien buscó «Andalucía o Murcia» callaría la mitad, así que no se pone
 * ninguna y `sinGuardar` lo dice antes de pulsar. Las fechas de publicación no
 * cuentan: una alerta solo mira lo que se publica desde que existe.
 *
 * shortcut: importe máximo, provincia y ventana de cierre se avisan en vez de
 * guardarse; subirlo pide columnas nuevas en `watchlist_rules`.
 */
export function alertaDeBusqueda({
  consulta,
  ccaa,
  tecnologia,
  interpretacion,
}: {
  /** Lo que se escribió, por si la respuesta no trae interpretación. */
  consulta: string;
  /** Las comunidades y tecnologías del ámbito aplicado. */
  ccaa: readonly string[];
  tecnologia: readonly string[];
  interpretacion: Interpretacion | null | undefined;
}): AlertaDeBusqueda {
  const prefill: Record<string, string> = {};
  const sinGuardar: string[] = [];
  const unico = (clave: string, valores: readonly string[], enPalabras: readonly string[] = valores) => {
    if (valores.length === 1) prefill[clave] = valores[0];
    else if (valores.length > 1) sinGuardar.push(enPalabras.join(" o "));
  };

  const i = interpretacion;
  const texto = (i?.texto ?? consulta).trim();
  if (texto) prefill.q = texto;
  const provincias = i?.provincia ?? [];
  // Con provincia en la frase, la comunidad de la barra sigue siendo cierta
  // (la contiene); dos lugares de la frase son una alternativa y no caben.
  if (ccaa.length > 0) unico("ccaa", ccaa);
  else if (provincias.length === 0) unico("ccaa", i?.ccaa ?? []);
  if (provincias.length > 0) sinGuardar.push([...(ccaa.length > 0 ? [] : (i?.ccaa ?? [])), ...provincias].join(" o "));
  unico("tecnologia", tecnologia);
  if (i) {
    if (i.importe_min != null) prefill.importe_min = String(i.importe_min);
    if (i.importe_max != null) sinGuardar.push(`Hasta ${formatCurrency(i.importe_max)}`);
    // Cero días de margen mínimo es, para la regla, sin adjudicar y sin vencer.
    if (i.en_plazo) prefill.plazo_min_dias = "0";
    else if (i.solo_abiertas) sinGuardar.push("Sin adjudicar");
    const cierre = textoFechas("Cierran", i.cierre_desde, i.cierre_hasta);
    if (cierre) sinGuardar.push(cierre);
    unico("procedimiento", i.procedimiento ?? [], i.procedimiento_etiquetas);
    unico("organo", i.organo ?? []);
  }
  return { href: `/mi-watchlist?prefill=${encodeURIComponent(JSON.stringify(prefill))}`, sinGuardar };
}
