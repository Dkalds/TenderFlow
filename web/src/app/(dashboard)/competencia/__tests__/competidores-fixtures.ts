/**
 * El mercado de referencia de las pruebas de Competidores.
 *
 * Está aquí y no en cada fichero porque todos sus tests hablan del mismo
 * mercado: si ACME deja de ser el líder en un sitio y no en otro, las
 * expectativas dejan de compararse entre sí.
 *
 * ACME tiene todas las métricas; BETA también, con `pct_monopolio` a 0 —un
 * dato, no una ausencia— y una baja media hecha de pocos contratos; GAMMA es el
 * caso incompleto a propósito: sin baja media ni identidad en el maestro.
 *
 * Los tipos son los generados del OpenAPI, no unos escritos a mano: si el
 * backend renombra un campo, estas fixtures dejan de compilar.
 */

import type { Competitor, CompetitorsData } from "../_hooks/competidores-types";
import type { Vencimiento } from "../_hooks/use-vencimientos";

export function competitor(over: Partial<Competitor> & { nombre: string }): Competitor {
  return {
    count: 0,
    importe: 0,
    cuota: 0,
    // Los que el backend rellena con su valor por defecto.
    comparables: 0,
    contratos_por_anio: 0,
    importe_medio: 0,
    n_organos: 0,
    pct_top_organo: 0,
    es_agrupacion: false,
    ...over,
  };
}

export const ACME = competitor({
  nombre: "Acme Sistemas",
  nif: "A11111111",
  empresa_id: 1,
  count: 10,
  importe: 1_000_000,
  cuota: 40,
  contratos_por_anio: 5,
  importe_medio: 100_000,
  comparables: 8,
  baja_media: 20,
  ofertas_medias: 3.5,
  pct_monopolio: 10,
  n_organos: 6,
  pct_top_organo: 30,
});

export const BETA = competitor({
  nombre: "Beta Consulting",
  nif: "B22222222",
  empresa_id: 2,
  count: 4,
  importe: 400_000,
  cuota: 16,
  contratos_por_anio: 2,
  importe_medio: 100_000,
  comparables: 3,
  baja_media: 5,
  ofertas_medias: 2,
  pct_monopolio: 0,
  n_organos: 2,
  pct_top_organo: 75,
});

export const GAMMA = competitor({
  nombre: "Gamma Redes",
  nif: "C33333333",
  count: 7,
  importe: 200_000,
  cuota: 8,
});

/** La respuesta de `/analytics/competitors` con los tres, comparada con un año antes. */
export function mercado(over: Partial<CompetitorsData> = {}): CompetitorsData {
  return {
    competitors: [ACME, BETA, GAMMA],
    importe_total: 2_500_000,
    total_adjudicaciones: 25,
    total_empresas: 3,
    hhi: 1856,
    comparables: 11,
    baja_media: 15,
    pct_oferta_unica: 27,
    pct_pyme: 18,
    truncado: false,
    limite_filas: 5000,
    anterior: {
      desde: "2025-01-01",
      hasta: "2025-12-31",
      importe_total: 2_000_000,
      total_adjudicaciones: 30,
      total_empresas: 4,
      hhi: 2500,
      comparables: 9,
      baja_media: 12,
      cobertura_ofertas_pct: 64,
      pct_oferta_unica: 30,
      ya_no_ganan: [],
    },
    ...over,
  };
}

export function vencimiento(over: Partial<Vencimiento> & { licitacion_id: string }): Vencimiento {
  return {
    titulo: "Soporte de sistemas",
    empresa: "Acme Sistemas",
    empresa_id: 1,
    es_ute: 0,
    organo_contratacion: "Aena",
    importe_adjudicado: 500_000,
    fecha_adjudicacion: "2024-02-28",
    fecha_fin_efectiva: "2027-02-28",
    fecha_fin_con_prorroga: null,
    fecha_fin_origen: "estimada",
    dias_restantes: 60,
    duracion_valor: 36,
    duracion_unidad: "MON",
    prorroga_meses: null,
    ccaa: "Madrid",
    cpv: "72000000",
    sistema_contratacion: null,
    riesgo_cambio: null,
    retencion_model_version: null,
    url: null,
    relicitacion_preparar: null,
    relicitacion_desde: null,
    relicitacion_central: null,
    relicitacion_hasta: null,
    relicitacion_grupo: null,
    relicitacion_n: null,
    relicitacion_licitacion_id: null,
    relicitacion_limite: null,
    ...over,
  };
}
