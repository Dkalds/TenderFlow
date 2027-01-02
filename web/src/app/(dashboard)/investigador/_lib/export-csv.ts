/**
 * Exportación a CSV de los resultados que ya están en pantalla.
 *
 * No pasa por `/exports/download`: el CSV se arma aquí con lo que la vista
 * tiene, así que la descarga solo se mide si se emite por `descargarBlob`. Las
 * celdas van por `csvBlob` (`@/lib/export`), como el resto de CSV compuestos en
 * el cliente: con BOM para que Excel lea las tildes, y un título que empiece
 * por `=` no se ejecuta como fórmula.
 */

import { csvBlob, descargarBlob } from "@/lib/export";
import { DUDA } from "./avisos";
import type { Contrato } from "./ficha";
import type { SearchResult } from "./types";

/** Los contratos de una pregunta. `dudas` vacía: comprobado. */
export function exportarContratos(contratos: Contrato[]) {
  const filas = contratos.map((c) => ({
    id_externo: c.id_externo,
    titulo: c.titulo,
    organo: c.organo,
    ccaa: c.ccaa,
    estado: c.estado,
    fecha_publicacion: c.fecha_publicacion,
    fecha_limite: c.fecha_limite,
    fecha_adjudicacion: c.fecha_adjudicacion,
    vence: c.vence,
    adjudicatarias: c.adjudicatarias.join("; "),
    presupuesto: c.presupuesto,
    adjudicado: c.adjudicado,
    baja_pct: c.baja_pct,
    tarifa_perfil: c.tarifa?.perfil,
    tarifa_eur_hora: c.tarifa?.eur_hora,
    dudas: c.dudas?.map((d) => DUDA[d]).join("; "),
  }));
  descargarBlob(
    `investigador_contratos_${Date.now()}.csv`,
    csvBlob([Object.keys(filas[0] ?? {}), ...filas.map((fila) => Object.values(fila))]),
    "investigador",
  );
}

const HEADERS = [
  "id_externo",
  "titulo",
  "organo",
  "ccaa",
  "estado",
  "fecha_limite",
  "importe",
  "coincide_en",
  "source",
];

export function exportCSV(results: SearchResult[], source: string | null) {
  const rows = results.map((r) => [
    r.id_externo,
    r.titulo,
    r.organo_contratacion,
    r.ccaa,
    r.estado,
    r.fecha_limite,
    r.importe,
    // Dónde casa: «anuncio», «pliego», «significado» o varios. Sustituye a la
    // columna `score`, que era un porcentaje relativo al primer resultado y se
    // leía como una relevancia que no era.
    r.coincide_en.join("+"),
    // La fuente es de la respuesta, no del resultado: llega una vez por
    // búsqueda.
    source,
  ]);
  descargarBlob(`investigador_resultados_${Date.now()}.csv`, csvBlob([HEADERS, ...rows]), "investigador");
}
