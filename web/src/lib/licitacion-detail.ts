import type {
  Adjudicatario,
  ConvocatoriaAnterior,
  Lote,
  LoteSinAdjudicar,
  ModificacionesDeLicitacion,
  Schemas,
  ScoredOpportunity,
  ScoringSignalsHealth,
} from "@/lib/api-types";
import type { SistemaContratacion } from "@/lib/sistema-contratacion";

/** Ficha de licitación tal como la consumen /detalle, el inspector y el comparador. */
export interface LicitacionDetail {
  id_externo: string;
  titulo: string | null;
  organo_contratacion: string | null;
  importe: number | null;
  estado: string | null;
  fecha_publicacion: string | null;
  ccaa: string | null;
  cpv: string | null;
  url: string | null;
  /** Fuente de ingesta (`placsp`, `ted`, `pscp`…): rotula `url`. Ver `lib/fuentes`. */
  fuente: string | null;
  tecnologia: string | null;
  tipo_contrato: string | null;
  /** F1.7 — código CODICE crudo; la etiqueta la pone `CodigoLegible`. */
  procedimiento?: string | null;
  tramitacion?: string | null;
  provincia: string | null;
  fecha_limite: string | null;
  fecha_inicio: string | null;
  fecha_fin: string | null;
  descripcion: string | null;
  /*
   * Lo que sigue lo manda solo `GET /licitaciones/{id}`: el comparador
   * construye fichas desde el listado, que no lo trae, y por eso es opcional.
   */
  /** Número de expediente tal como lo publica el órgano (sin prefijo de fuente). */
  expediente?: string | null;
  nuts_code?: string | null;
  /** Duración publicada: `duracion_unidad` es `ANN`, `MON` o `DAY`. */
  duracion_valor?: number | null;
  duracion_unidad?: string | null;
  /** Texto de la fuente sobre prórrogas, tal cual. */
  prorroga_descripcion?: string | null;
  /** ADR-032 §A: `sin_iva`, `con_iva` o `desconocido`; dice qué es `importe`. */
  importe_tipo?: string | null;
  importe_con_iva?: number | null;
  valor_estimado?: number | null;
  fecha_actualizacion_fuente?: string | null;
  /** Acuerdo marco, SDA, basado en uno de ellos o ninguno; `null` si la fuente no lo dice. */
  sistema_contratacion?: SistemaContratacion | null;
  /** Lista vacía = lote único implícito, no «sin medir». */
  lotes?: Lote[];
  /** A cuántos lotes puede ir una empresa y cuántos puede llevarse; `null` si el anuncio no lo dice. */
  max_lotes_oferta?: number | null;
  max_lotes_adjudicacion?: number | null;
  /** `null` = no consta, que no es «sin fondos». */
  fondos?: Schemas["FondosPublicados"] | null;
  contacto?: Schemas["ContactoPublicado"] | null;
  /**
   * Quién lo ganó, por lote cuando lo hay. Opcional porque el comparador
   * también construye fichas desde el listado, que no lo trae; la ficha de
   * `GET /licitaciones/{id}` lo manda siempre (lista vacía si no hay).
   */
  adjudicatarios?: Adjudicatario[];
  /** Lo que se cerró sin ganador. Vacía = la fuente no lo ha publicado. */
  sin_adjudicar?: LoteSinAdjudicar[];
  /** La convocatoria fallida que esta parece volver a sacar, si la hay. */
  parece_relanzar_a?: ConvocatoriaAnterior | null;
  /** Modificaciones publicadas (art. 207.3 LCSP); solo la manda `GET /licitaciones/{id}`. */
  modificaciones?: ModificacionesDeLicitacion;
  /** A cuántos días paga la administración; sin dato de Hacienda, `null`. */
  pago?: Schemas["PagoAdministracion"] | null;
  score?: number;
  /** Banda del scoring (`Caliente|Atractiva|Tibia|Descarte`), si ya llegó. */
  band?: string | null;
  score_desglose?: Record<string, number>;
  /** Puntos máximos de cada dimensión del desglose. */
  score_pesos?: Record<string, number>;
  /** El mismo cálculo en castellano, frase a frase; lo redacta el backend. */
  score_explicacion?: string[];
  risk_flags?: string[];
  /** Con qué señales se calculó el score: dice si falta el perfil de la empresa. */
  score_signals?: ScoringSignalsHealth | null;
}

/**
 * ¿Es la descripción el resumen automático de PLACSP? Hay anuncios cuya
 * «descripción» es solo «Id licitación: …; Órgano de Contratación: …; Importe:
 * …; Estado: PUB»: ninguna palabra que la ficha no diga ya, y el estado en su
 * código crudo. Se omite; cualquier otra descripción se enseña.
 */
export function esResumenDeMetadatos(descripcion: string): boolean {
  return /^\s*Id licitaci[oó]n:/i.test(descripcion);
}

/**
 * La ficha con su puntuación. `GET /licitaciones/{id}` no la trae: llega aparte,
 * de `GET /analytics/scoring`, y puede no llegar.
 */
export function conPuntuacion(
  ficha: LicitacionDetail,
  puntuada: ScoredOpportunity | null | undefined,
  signals?: ScoringSignalsHealth | null,
): LicitacionDetail {
  if (!puntuada) return ficha;
  return {
    ...ficha,
    score: puntuada.score,
    band: puntuada.band,
    score_desglose: puntuada.desglose,
    score_pesos: puntuada.pesos,
    score_explicacion: puntuada.explicacion,
    risk_flags: puntuada.risk_flags,
    score_signals: signals,
  };
}
