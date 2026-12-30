/** Datos completos de la búsqueda para los tests: el contrato no tiene campos opcionales. */
import type { Interpretacion, SearchResult } from "../_lib/types";

export function resultado(extra: Partial<SearchResult> = {}): SearchResult {
  return {
    id_externo: "EXP 1/2026",
    titulo: "Mantenimiento de licencias SAP",
    organo_contratacion: "Ayuntamiento de Sevilla",
    importe: 800000,
    descripcion: "Renovación de licencias.",
    url: "https://contrataciondelestado.es/exp-1",
    fecha_publicacion: "2026-03-10",
    fecha_limite: "2099-11-12",
    ccaa: "Andalucía",
    estado: "PUB",
    tecnologia: "ERP, SAP",
    score: 1,
    coincide_en: ["anuncio"],
    terminos_ausentes: [],
    titulo_tramos: [
      { texto: "Mantenimiento de ", resaltado: false },
      { texto: "licencias", resaltado: true },
      { texto: " SAP", resaltado: false },
    ],
    extracto: [
      { texto: "Renovación de ", resaltado: false },
      { texto: "licencias", resaltado: true },
    ],
    pasaje: null,
    ...extra,
  };
}

export function interpretacion(extra: Partial<Interpretacion> = {}): Interpretacion {
  return {
    texto: "mantenimiento sap",
    terminos: ["mantenimiento", "sap"],
    ccaa: [],
    importe_min: null,
    importe_max: null,
    en_plazo: false,
    solo_abiertas: false,
    fecha_desde: null,
    fecha_hasta: null,
    orden: "relevancia",
    ...extra,
  };
}
