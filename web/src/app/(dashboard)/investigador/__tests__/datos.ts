/** Datos completos de la búsqueda para los tests: el contrato no tiene campos opcionales. */
import { vi } from "vitest";
import type { PreguntasInvestigador } from "../_hooks/use-conversacion";
import type { Respuesta } from "../_hooks/use-preguntas";
import type { Punto } from "../_lib/criba";
import type { Contrato, Ficha } from "../_lib/ficha";
import type { PaginasPliego } from "../_lib/mural";
import type { Interpretacion, SearchResult } from "../_lib/types";

export function contrato(extra: Partial<Contrato> = {}): Contrato {
  return {
    id_externo: "EXP-1",
    titulo: "Mantenimiento SAP",
    organo: "INTA",
    estado: "ADJ",
    ccaa: "Madrid",
    fecha_publicacion: "2025-03-10",
    fecha_limite: null,
    fecha_adjudicacion: "2025-06-02",
    vence: null,
    adjudicatarias: ["ACME SL"],
    presupuesto: 100000,
    adjudicado: 80000,
    baja_pct: 20,
    baja_base: 100000,
    baja_adjudicado: 80000,
    tarifa: null,
    dudas: [],
    ...extra,
  };
}

/** La ficha como la devuelve la API: con lo que no se pidió, también. */
export function fichaLeida(extra: Ficha = {}): NonNullable<Respuesta["ficha"]> {
  return {
    tecnologias: [],
    texto: [],
    organos: [],
    organos_excluir: [],
    empresas: [],
    ccaa: [],
    provincia: [],
    procedimiento: [],
    perfiles: [],
    salida: "listado",
    medida: "contratos",
    por_anio: false,
    orden: "recientes",
    ...extra,
  } as NonNullable<Respuesta["ficha"]>;
}

/** Lo que responde la API a una pregunta. */
export function respuesta(extra: Partial<Respuesta> = {}): Respuesta {
  return {
    salida: "resultado",
    motivo: null,
    asunto: null,
    otra_pregunta: false,
    total: 0,
    total_dudosos: 0,
    contratos: [],
    dudosos: [],
    cercanos: [],
    ranking: [],
    cifras: [],
    avisos: [],
    organismos: [],
    sin_resolver: [],
    ...extra,
  };
}

/** La conversación en pantalla, con sus salidas dobladas. */
export function preguntas(extra: Partial<PreguntasInvestigador> = {}): PreguntasInvestigador {
  return {
    activas: true,
    modo: "pregunta",
    caida: null,
    respuesta: respuesta(),
    contratos: [],
    ficha: { tecnologias: ["SAP"] },
    anteriores: [],
    cargando: false,
    leyendo: false,
    actualizando: false,
    error: null,
    reintentar: vi.fn(),
    corregir: vi.fn(),
    mostrarMas: null,
    cargandoMas: false,
    comoPalabras: vi.fn(),
    nueva: vi.fn(),
    ...extra,
  };
}

/** Un contrato del dibujo. */
export function punto(extra: Partial<Punto> = {}): Punto {
  return {
    id_externo: "EXP-1",
    titulo: "Mantenimiento SAP",
    organo: "INTA",
    baja_pct: null,
    duda: null,
    importe: null,
    vence: null,
    anio: null,
    ...extra,
  };
}

/** En qué páginas de un pliego está lo buscado. */
export function paginasPliego(extra: Partial<PaginasPliego> = {}): PaginasPliego {
  return {
    licitacion_id: "EXP 1/2026",
    documento_id: 7,
    tipo: "tecnico",
    filename: "PPT.pdf",
    paginas: 30,
    con_todo: [],
    con_parte: [],
    ...extra,
  };
}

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
