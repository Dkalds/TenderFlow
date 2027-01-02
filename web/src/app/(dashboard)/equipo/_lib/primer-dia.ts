/** El primer día: de un NIF a una empresa con su nombre, sus papeles y su gente. */
import { esNifValido } from "@/lib/legal-placeholder";
import { formatCompactCurrency, formatNumber } from "@/lib/utils";
import type { ResultadoInvitar } from "../_hooks/use-invitations";

/** El NIF como lo guarda el servidor, o `null` si no puede ser uno. */
export function nifLimpio(texto: string): string | null {
  const nif = texto
    .toUpperCase()
    .replace(/[^A-Z0-9]/g, "")
    .replace(/^ES(?=.{9}$)/, "");
  return esNifValido(nif) ? nif : null;
}

export const contratosEnTexto = (n: number): string => (n === 1 ? "1 contrato" : `${formatNumber(n)} contratos`);

/** Lo que se dice de la empresa que se ha encontrado. De las demás cosas que gane, aquí no se sabe. */
export function loGanado(contratos: number, importe: number): string {
  if (!contratos) return "No vemos contratos tuyos de tecnología.";
  const cuanto = importe ? `: ${formatCompactCurrency(importe)}` : "";
  return `Has ganado ${contratosEnTexto(contratos)} de tecnología${cuanto}.`;
}

/** Cómo queda el equipo al acabar: a quién se espera o cuántas personas sois ya. */
export function comoQueda({ entran, invitados }: Pick<ResultadoInvitar, "entran" | "invitados">): string {
  if (invitados.length)
    return invitados.length === 1 ? "Falta que acepte 1 persona." : `Falta que acepten ${invitados.length} personas.`;
  return entran.length ? `Ya sois ${entran.length + 1}.` : "Invita a alguien cuando quieras.";
}
