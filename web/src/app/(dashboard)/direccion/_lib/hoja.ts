/**
 * Las frases de la hoja de Resultado: la conclusión de cada bloque dicha con
 * palabras. Las tasas, los márgenes y qué diferencia es concluyente vienen del
 * backend (ADR-014); aquí solo se elige cómo se dice cada caso.
 */
import type { Schemas } from "@/lib/api-types";
import { etiquetaMotivo } from "@/lib/motivos-perdida";
import { nombreTecnologia } from "@/lib/tecnologias";
import { formatNumber } from "@/lib/utils";
import type { Corte } from "./formato";

export type FilaCorte = NonNullable<Corte["filas"]>[number];
type Perdida = Schemas["PerdidaPorMotivo"];

/** «Ganas 4 de cada 10». `tasa` va de 0 a 1. */
export function fraseTasa(tasa: number): string {
  if (tasa <= 0) return "Aún no has ganado ninguna";
  if (tasa >= 1) return "Las has ganado todas";
  const deDiez = Math.round(tasa * 10);
  // Ni «0 de cada 10» habiendo ganado alguna, ni «10 de cada 10» habiendo perdido otra.
  if (deDiez === 0) return `Ganas 1 de cada ${formatNumber(Math.round(1 / tasa))}`;
  return `Ganas ${Math.min(deDiez, 9)} de cada 10`;
}

/** Los nombres de tecnología que no caben en una frase ni en una fila. */
const NOMBRE_CORTO: Record<string, string> = {
  MICROSOFT: "Microsoft",
  ERP: "ERP",
  CRM: "CRM",
  CLOUD_INFRA: "Infraestructura",
  DESARROLLO: "Desarrollo",
  GIS: "GIS",
  PUESTO_TRABAJO: "Puesto de trabajo",
};

/** El nombre de una fila de un corte, como se lee en una frase. */
export function nombreFila(corte: Pick<Corte, "clave">, fila: FilaCorte): string {
  if (fila.clave === "sin clasificar") return "Sin clasificar";
  if (fila.etiqueta) return fila.etiqueta;
  return corte.clave === "tecnologia" ? (NOMBRE_CORTO[fila.clave] ?? nombreTecnologia(fila.clave)) : fila.clave;
}

/** Lo que destaca de un corte, solo si su margen de error queda entero a un lado de la media. */
export function fraseCorte(corte: Corte): string | null {
  const destaca = (posicion: FilaCorte["posicion"]) => {
    const fila = corte.filas?.find((f) => f.posicion === posicion && f.clave !== "sin clasificar");
    return fila ? nombreFila(corte, fila) : null;
  };
  const fuerte = destaca("por_encima");
  const flojo = destaca("por_debajo");
  const frases = [fuerte ? `Tu fuerte es ${fuerte}.` : null, flojo ? `${flojo} se te resiste.` : null];
  return frases.filter(Boolean).join(" ") || null;
}

/** Las filas que se enseñan de un corte: las de más cierres, primero las que más ganas. */
export function filasPrincipales(corte: Corte, cuantas: number): FilaCorte[] {
  const conBase = new Set(corte.filas?.map((fila) => fila.clave));
  return [...(corte.filas ?? []), ...(corte.filas_sin_base ?? [])]
    .sort((a, b) => b.n - a.n)
    .slice(0, cuantas)
    .sort(
      (a, b) =>
        Number(conBase.has(b.clave)) - Number(conBase.has(a.clave)) || (b.valor ?? 0) - (a.valor ?? 0) || b.n - a.n,
    );
}

const POR_QUE: Record<string, string> = {
  precio: "por precio",
  tecnica: "por la oferta técnica",
  solvencia: "por solvencia",
  plazo: "por plazo",
  no_presentada: "sin presentar",
};

/** «La mitad se te va por precio», o `null` si ningún motivo manda. */
export function frasePerdidas(perdidas: readonly Perdida[]): string | null {
  const [primera] = [...perdidas].sort((a, b) => b.pct - a.pct);
  const porque = primera && POR_QUE[primera.motivo];
  if (!porque || primera.pct < 0.3) return null;
  if (primera.pct >= 0.95) return `Casi todas se te van ${porque}`;
  if (primera.pct > 0.55) return `Más de la mitad se te va ${porque}`;
  if (primera.pct >= 0.45) return `La mitad se te va ${porque}`;
  return `${Math.round(primera.pct * 10)} de cada 10 se te van ${porque}`;
}

export function motivoCorto(motivo: string): string {
  return motivo === "sin_codificar" ? "Sin motivo" : etiquetaMotivo(motivo);
}
