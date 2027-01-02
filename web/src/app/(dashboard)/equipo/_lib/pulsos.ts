/** Equipo › Actividad: cómo se dibuja lo que se movió en cada oferta y con qué palabras se cuenta. */
import { cuandoToca, statusLabel } from "@/components/pursuits/pursuit-presenters";
import type { OrganizationMember } from "@/hooks/use-organization";
import type { PursuitStatus } from "@/hooks/use-pursuits";
import type { Schemas } from "@/lib/api-types";
import { formatNumber, formatPartesDia } from "@/lib/utils";
import { pasoDeEvento } from "../../direccion/_lib/actividad";
import { cuantasLleva, nombreCorto, nombreOferta, type OfertaPulso, type Pulso } from "./personas";

export type Momento = Schemas["MomentoPulso"];

/** Los días que cubre el pulso; el último es hoy. */
export const DIAS = 14;
const HOY = DIAS - 1;

/* ── El dibujo ────────────────────────────────────────────────────────── */

export const ANCHO = 560;
export const ALTO = 47;
const BASE = ALTO - 9;
const ALTURA: Record<number, number> = { 1: 9, 2: 17, 3: 27 };

/** Dónde cae un día, de 0 a 1. Deja medio día a cada lado para que el latido no se corte. */
export const sitio = (dia: number) => (dia + 0.5) / DIAS;

/** El trazo de una oferta: un latido por día con movimiento y la línea en la que se queda después. */
export function trazo(momentos: readonly Momento[]): { latidos: string; resto: string } {
  // Lo de antes de abrirse no existe: la línea nace con ella.
  const nace = momentos[0]?.evento === "pursuit.created" ? sitio(momentos[0].dia) * ANCHO - 7 : 0;
  let latidos = `M${nace.toFixed(1)} ${BASE}`;
  for (const { dia, fuerza } of momentos) {
    const x = sitio(dia) * ANCHO;
    latidos += `H${(x - 7).toFixed(1)}L${(x - 2).toFixed(1)} ${BASE - (ALTURA[fuerza] ?? ALTURA[1])}L${(x + 3).toFixed(1)} ${BASE + 5}L${(x + 6).toFixed(1)} ${BASE}`;
  }
  const ultimo = momentos.at(-1);
  const fin = ultimo ? sitio(ultimo.dia) * ANCHO + 6 : 0;
  return { latidos: ultimo ? latidos : "", resto: `M${fin.toFixed(1)} ${BASE}H${ANCHO}` };
}

/** Los días que se rotulan sobre la lista: el primero, dos por el medio y hoy. */
export function rotulosDias(desde: string): { dia: number; texto: string }[] {
  const inicio = Date.parse(`${desde}T00:00:00Z`);
  return [0, 4, 9, HOY].map((dia) => ({
    dia,
    texto:
      dia === HOY
        ? "hoy"
        : formatPartesDia(new Date(inicio + dia * 86_400_000), { weekday: "short", day: "numeric", timeZone: "UTC" }),
  }));
}

/* ── Las palabras ─────────────────────────────────────────────────────── */

export const hace = (dias: number) => cuandoToca(-dias);
export const cuandoFue = ({ dia }: Momento) => hace(HOY - dia);

/** El ledger puede no saber quién fue: una cuenta de baja o una tarea que se creó sola. */
export const quienFue = ({ actor }: Momento) => actor?.split(" ")[0] ?? "Alguien del equipo";

const PASO: Record<string, (detalle: string | null | undefined) => string> = {
  "pursuit.created": () => "Abrió la oferta",
  "pursuit.imported": () => "Importó la oferta del histórico",
  "pursuit.updated": () => "Cambió los datos de la oferta",
  comentario: () => "Escribió en la conversación",
  tarea_creada: (tarea) => (tarea ? `Añadió la tarea «${tarea}»` : "Añadió una tarea"),
  tarea_hecha: (tarea) => (tarea ? `Terminó «${tarea}»` : "Terminó una tarea"),
};

/** Lo que pasó ese día, en una frase que ya sabe de qué oferta se habla. */
export function queHizo({ evento, cambios = [], detalle, movimientos }: Momento): string {
  const hasta = (campo: string) => cambios.find((cambio) => cambio.campo === campo)?.hasta;
  const decision = hasta("decision");
  const fase = hasta("status") as PursuitStatus | null | undefined;
  const suelto = pasoDeEvento(evento, cambios);
  const paso =
    decision === "go"
      ? "Decidió ir a por ella"
      : decision === "no_go"
        ? "Decidió no ir a por ella"
        : fase
          ? `La pasó a «${statusLabel(fase) ?? fase}»`
          : (PASO[evento]?.(detalle) ?? suelto.charAt(0).toUpperCase() + suelto.slice(1));
  const mas = movimientos - 1;
  return mas > 0 ? `${paso} y ${formatNumber(mas)} ${mas === 1 ? "cosa" : "cosas"} más` : paso;
}

/** Cuándo fue lo último, para el final de la fila. */
export const ultimoDe = ({ quieta, dias_sin_moverse: dias }: OfertaPulso) =>
  quieta ? `${formatNumber(dias)} días quieta` : hace(dias);

/* ── Qué se enseña ────────────────────────────────────────────────────── */

/** Las quietas arriba: son las que esperan a alguien. Con una persona, solo donde lleva algo o ha estado. */
export function queEnsenar(pulso: Pulso, persona: number | null): OfertaPulso[] {
  const suyas = (pulso.ofertas ?? []).filter(
    ({ responsable_user_id, momentos }) =>
      persona == null ||
      responsable_user_id === persona ||
      momentos?.some(({ actor_user_id }) => actor_user_id === persona),
  );
  return [...suyas.filter(({ quieta }) => quieta), ...suyas.filter(({ quieta }) => !quieta)];
}

interface Frase {
  primera: string;
  segunda: string | null;
  espera: boolean;
}

export function fraseActividad(pulso: Pulso, ofertas: readonly OfertaPulso[], persona: string | null): Frase {
  const quietas = ofertas.filter(({ quieta }) => quieta);
  const peor = quietas.toSorted((a, b) => b.dias_sin_moverse - a.dias_sin_moverse)[0];
  const n = pulso.movidas_semana;
  const primera = persona
    ? ofertas.length
      ? `En qué anda ${persona}.`
      : `${persona} no está en ninguna oferta.`
    : !pulso.ofertas?.length
      ? "Todavía no hay ofertas abiertas."
      : n === 0
        ? "Esta semana no se ha movido nada."
        : `${formatNumber(n)} ${n === 1 ? "oferta se ha" : "ofertas se han"} movido esta semana.`;
  if (!peor) return { primera, segunda: ofertas.length ? "Ninguna se ha quedado quieta." : null, espera: false };
  return {
    primera,
    segunda:
      quietas.length === 1
        ? `${nombreOferta(peor)} lleva ${formatNumber(peor.dias_sin_moverse)} días quieta.`
        : `${formatNumber(quietas.length)} llevan una semana o más quietas.`,
    espera: true,
  };
}

/** A quién proponerla: quien menos lleva de quienes pueden escribir. */
export function aQuienPasarla(pulso: Pulso, candidatos: readonly OrganizationMember[]): OrganizationMember | undefined {
  const lleva = ({ user_id }: OrganizationMember) => cuantasLleva(pulso, user_id) ?? 0;
  return candidatos.toSorted((a, b) => lleva(a) - lleva(b))[0];
}

export function pasarlaA(pulso: Pulso, persona: OrganizationMember, yo: number | undefined): string {
  const lleva = cuantasLleva(pulso, persona.user_id) ?? 0;
  if (persona.user_id === yo) return "Llevarla yo";
  return `Pasarla a ${nombreCorto(persona)}, que ${lleva ? `lleva ${formatNumber(lleva)}` : "no lleva ninguna"}`;
}
