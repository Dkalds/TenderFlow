import type { EvidenceRef } from "@/lib/api-types";
import { formatCurrency, formatPercent } from "@/lib/utils";

/** La fila común de lo que piden, venga del anuncio o del pliego, y cómo se escriben sus cifras. */

export interface Requisito {
  titulo: string;
  detalle?: string | null;
  /** «5 años de experiencia», «67.200 €»: lo medible, para leerlo de un vistazo. */
  datos: string[];
  /** Páginas del pliego que lo dicen; el anuncio no lleva. */
  citas: EvidenceRef[];
  /** Solo cuando la lectura no es firme: una confianza alta no se anuncia. */
  confianza?: "media" | "baja";
  /** Cómo lo llama el contraste con tu capacidad (`GET …/checklist`). */
  contraste?: { familia: FamiliaContrastada; texto: string };
}

export interface Criterio extends Requisito {
  /** Peso sobre 100. Sin él, el publicado va en `datos` tal cual: no se convierte. */
  pct: number | null;
  esPrecio: boolean;
  hijos: { texto: string; peso: string | null }[];
}

type FamiliaContrastada = "certifications" | "technical_solvency" | "economic_solvency" | "team_requirements";

export const sinVacios = (partes: (string | null | undefined | false)[]): string[] =>
  partes.filter((parte): parte is string => Boolean(parte));

export function porcentaje(valor: number): string {
  return formatPercent(valor, Number.isInteger(valor) ? 0 : 1);
}

/** Un código de moneda mal formado haría lanzar a `Intl`: se cae al euro. */
export function importe(valor: number, moneda?: string | null): string {
  return formatCurrency(valor, "es-ES", moneda && /^[A-Z]{3}$/.test(moneda) ? moneda : "EUR");
}
