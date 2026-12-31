/** El primer día: de un NIF a una empresa con su nombre, sus papeles y su gente. */
import type { Schemas } from "@/lib/api-types";
import { esNifValido } from "@/lib/legal-placeholder";
import { formatNumber } from "@/lib/utils";
import type { ResultadoInvitar } from "../_hooks/use-invitations";

type Contrato = Schemas["CompetitiveCompanyAwardDTO"];

/** Los contratos que se piden de una empresa, los últimos: con más, contarlos por tecnología sería a medias. */
export const TOPE_CONTRATOS = 100;
/** Las mismas que se importan como ámbito de la empresa (`construirPropuestaEmpresa`). */
const TOPE_TORRES = 5;

/** El NIF como lo guarda el servidor, o `null` si no puede ser uno. */
export function nifLimpio(texto: string): string | null {
  const nif = texto
    .toUpperCase()
    .replace(/[^A-Z0-9]/g, "")
    .replace(/^ES(?=.{9}$)/, "");
  return esNifValido(nif) ? nif : null;
}

/** Lo que se dice de la empresa que se ha encontrado. */
export function loGanado(contratos: number, importe: string): string {
  if (!contratos) return "Todavía sin contratos ganados.";
  return `Has ganado ${contratos === 1 ? "1 contrato" : `${formatNumber(contratos)} contratos`}: ${importe}.`;
}

/** Cómo queda el equipo al acabar: a quién se espera o cuántas personas sois ya. */
export function comoQueda({ entran, invitados }: Pick<ResultadoInvitar, "entran" | "invitados">): string {
  if (invitados.length)
    return invitados.length === 1 ? "Falta que acepte 1 persona." : `Falta que acepten ${invitados.length} personas.`;
  return entran.length ? `Ya sois ${entran.length + 1}.` : "Invita a alguien cuando quieras.";
}

export interface Torre {
  tecnologia: string;
  contratos: number;
}

/** Una torre por tecnología con contratos ganados, de más a menos y, a igualdad, la del más reciente. */
export function torresDe(contratos: readonly Contrato[]): Torre[] {
  const cuenta = new Map<string, number>();
  for (const { tecnologia } of contratos)
    for (const una of new Set(tecnologia?.split(",").map((nombre) => nombre.trim())))
      if (una) cuenta.set(una, (cuenta.get(una) ?? 0) + 1);
  return [...cuenta]
    .map(([tecnologia, veces]) => ({ tecnologia, contratos: veces }))
    .sort((a, b) => b.contratos - a.contratos)
    .slice(0, TOPE_TORRES);
}
