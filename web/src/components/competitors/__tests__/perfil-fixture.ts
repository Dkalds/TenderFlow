/** El perfil de una empresa con todo lo que la API da siempre; los tests añaden lo demás. */

import type { CompanyBreakdown, CompanyProfileData } from "../company-profile-types";

export const reparto = (label: string, extra: Partial<CompanyBreakdown> = {}): CompanyBreakdown => ({
  label,
  contratos: 3,
  importe: 120_000,
  cuota_empresa_pct: 40,
  ...extra,
});

export const PERFIL: CompanyProfileData = {
  empresa: { empresa_id: 7, nombre: "Ejemplo Digital", es_ute: false },
  scope: {},
  actividad_historica: { contratos: 8, importe_total: 900_000 },
  totales: {
    contratos: 12,
    importe_total: 480_000,
    importe_mediano: 35_000,
    comparables: 9,
    baja_media_pct: 14.2,
    ofertas_medias: 3.4,
    cobertura_ofertas_pct: 82,
    organos: 5,
    territorios: 3,
    familias_cpv: 2,
    pct_oferta_unica: 25,
    pct_mayor_contrato: 20,
    pct_dos_mayores_contratos: 35,
  },
  posicion_mercado: { cuota_pct: 4.5, rank: 6, empresas: 210, importe_segmento: 9_000_000 },
  comparacion: {
    desde: "2026-01-01",
    hasta: "2026-12-31",
    anterior_desde: "2025-01-01",
    anterior_hasta: "2025-12-31",
    contratos: 12,
    contratos_anterior: 15,
    importe: 480_000,
    importe_anterior: 400_000,
    variacion_importe_pct: 20,
    variacion_contratos_pct: -20,
  },
  concentracion_clientes: { top1_contratos_pct: 30, top1_importe_pct: 45, top3_importe_pct: 80 },
  corte_min_n: 5,
};
