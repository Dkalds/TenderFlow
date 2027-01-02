/** Quién es quién en Equipo › Personas: qué lleva cada uno y quién seguiría con lo suyo. */
import { cuandoToca } from "@/components/pursuits/pursuit-presenters";
import type { OrganizationMember, OrganizationRole } from "@/hooks/use-organization";
import type { Schemas } from "@/lib/api-types";
import { daysLeft, formatNumber, formatPartesDia } from "@/lib/utils";
import type { OrganizationInvitation } from "../_hooks/use-invitations";
import { ROLE_LABELS, type RolAsignable } from "./etiquetas";

export type Pulso = Schemas["PulsoEquipo"];
export type OfertaPulso = Schemas["OfertaPulso"];
export type Relevo = Schemas["OrganizationRelevo"];

/** Lo que enseña la ficha: a alguien del equipo o una invitación. */
export type Elegida = { persona: number; invitacion?: undefined } | { invitacion: number; persona?: undefined };

/** De la playa a la cima: la posición es la altura en la isla. */
export const ROLES = ["viewer", "member", "admin", "owner"] as const satisfies readonly OrganizationRole[];

/** Lo que gana cada altura, en una línea. Es lo que aplica el backend, contado; no lo decide. */
export const PUEDE: Record<OrganizationRole, string> = {
  viewer: "Ve el trabajo del equipo, también precios, sin cambiarlo",
  member: "Abre y lleva ofertas, y crea sus reglas",
  admin: "Invita, declara la empresa, lleva las claves y ve Dirección",
  owner: "Nombra administradores, traspasa y borra",
};

/** Los tonos de cada altura, los mismos en la isla y en la escalera de la ficha. */
export const TONO_ALTURA = [
  { relleno: "fill-cumbre-honda", fondo: "bg-cumbre-honda", tinta: "text-rail-foreground" },
  { relleno: "fill-rio-1", fondo: "bg-rio-1", tinta: "text-rail-foreground" },
  { relleno: "fill-cumbre-media", fondo: "bg-cumbre-media", tinta: "text-rail" },
  { relleno: "fill-cumbre-cima", fondo: "bg-cumbre-cima", tinta: "text-rail" },
] as const;

/** Una invitación a punto de caducar pide algo; con más margen, solo espera. */
const DIAS_URGENTE = 2;

export const ofertas = (n: number) => (n ? `${formatNumber(n)} ${n === 1 ? "oferta" : "ofertas"}` : "sin ofertas");

/**
 * A qué roles puede llevar a alguien quien mira. Repite la regla del backend para no
 * ofrecer lo que rechazaría: la propiedad solo se traspasa, y a otro administrador
 * solo lo cambia quien tiene la propiedad.
 */
export function rolesPosibles(
  miRol: OrganizationRole | undefined,
  persona: Pick<OrganizationMember, "role" | "user_id">,
  yo: number | undefined,
): RolAsignable[] {
  if (persona.role === "owner") return [];
  if (miRol === "owner") return ["viewer", "member", "admin"];
  if (miRol !== "admin" || (persona.role === "admin" && persona.user_id !== yo)) return [];
  return ["viewer", "member"];
}

/**
 * Lo que hay que saber antes de bajar a alguien, porque deshacerlo no lo devuelve;
 * `null` si no se pierde nada. Quien baja de administrar no puede volver a subirse.
 */
export function antesDeBajar(persona: OrganizationMember, role: RolAsignable, soyYo: boolean): string | null {
  if (ROLES.indexOf(role) >= ROLES.indexOf(persona.role)) return null;
  const sePierde = [
    ...(role === "viewer" ? [`${soyYo ? "tus" : "sus"} reglas dejan de compartirse con el equipo`] : []),
    ...(persona.role === "admin"
      ? [
          `${soyYo ? "tus" : "sus"} webhooks se apagan`,
          `las invitaciones que ${soyYo ? "mandaste" : "mandó"} dejan de valer`,
        ]
      : []),
  ];
  const lista = new Intl.ListFormat("es").format(sePierde);
  const consecuencia = `${lista.charAt(0).toUpperCase()}${lista.slice(1)}.`;
  return soyYo
    ? `¿Dejas de administrar el equipo? ${consecuencia} Para volver, tendrá que subirte quien tiene la propiedad.`
    : `¿Bajas a ${nombreCorto(persona)} a ${ROLE_LABELS[role].toLowerCase()}? ${consecuencia} Eso no vuelve al deshacer.`;
}

export const nombreCompleto = ({ display_name, email, user_id }: OrganizationMember) =>
  display_name ?? email ?? `Usuario ${user_id}`;

/** El que cabe bajo su inicial: el nombre de pila o lo de antes de la arroba. */
export function nombreCorto(persona: Pick<OrganizationMember, "display_name" | "email" | "user_id">): string {
  return persona.display_name?.trim().split(/\s+/)[0] || deCorreo(persona) || `Usuario ${persona.user_id}`;
}

/** De quien aún no ha entrado solo se sabe el correo. */
export function deCorreo({ email }: { email?: string | null }): string {
  const antes = email?.split("@")[0] ?? "";
  return antes.charAt(0).toUpperCase() + antes.slice(1);
}

export const inicial = (nombre: string) => nombre.charAt(0).toUpperCase();

/** Activas primero por rol, de la cima a la playa, y dentro por antigüedad. */
export function enElEquipo(miembros: readonly OrganizationMember[]): OrganizationMember[] {
  return miembros
    .filter(({ status }) => status === "active")
    .sort((a, b) => ROLES.indexOf(b.role) - ROLES.indexOf(a.role) || a.created_at.localeCompare(b.created_at));
}

export const yaNoEstan = (miembros: readonly OrganizationMember[]) =>
  miembros.filter(({ status }) => status !== "active");

/** «hasta junio»; con el año si no es este. */
export function hastaCuando({ updated_at }: OrganizationMember, ahora = new Date()): string {
  const fecha = new Date(updated_at);
  const conAnio = fecha.getFullYear() !== ahora.getFullYear();
  return `hasta ${formatPartesDia(fecha, { month: "long", ...(conAnio && { year: "numeric" }) })}`;
}

export interface Espera {
  texto: string;
  urgente: boolean;
}

export function esperaDe({ expires_at, status }: OrganizationInvitation, ahora = Date.now()): Espera {
  if (status === "expired") return { texto: "caducó", urgente: true };
  const dias = daysLeft(expires_at, ahora) ?? 0;
  if (dias <= 1) return { texto: dias < 1 ? "caduca hoy" : "caduca mañana", urgente: true };
  return { texto: `quedan ${dias} días`, urgente: dias <= DIAS_URGENTE };
}

/** Lo que va bajo «Tu equipo: 6 personas.»; `null` si no espera nadie. */
export function fraseDeEspera(invitaciones: readonly OrganizationInvitation[]): Espera | null {
  const urgentes = invitaciones.filter((invitacion) => esperaDe(invitacion).urgente);
  if (urgentes.length === 1) return { texto: `${deCorreo(urgentes[0])} aún no ha entrado.`, urgente: true };
  if (urgentes.length > 1) return { texto: `${urgentes.length} invitaciones se quedan sin plazo.`, urgente: true };
  if (invitaciones.length === 0) return null;
  // No «en camino»: la lista no dice si el correo llegó a salir.
  return {
    texto: `${formatNumber(invitaciones.length)} ${invitaciones.length === 1 ? "invitación" : "invitaciones"} sin aceptar.`,
    urgente: false,
  };
}

export const nombreOferta = ({ organo, titulo }: OfertaPulso) => organo ?? titulo;

export function cuandoCierra({ plazo }: OfertaPulso): string {
  const dias = plazo ? daysLeft(plazo) : null;
  if (dias == null) return "sin fecha";
  return dias < 0 ? "plazo cerrado" : cuandoToca(dias);
}

/** Lo que hay que dejar en otras manos: las que están a su nombre y las tareas que tiene en las demás. */
export function loQueLleva(pulso: Pulso, userId: number) {
  const suyas = (pulso.ofertas ?? []).filter(({ responsable_user_id }) => responsable_user_id === userId);
  const conTareas = (pulso.ofertas ?? []).filter(
    ({ responsable_user_id, tareas }) => responsable_user_id !== userId && tareas?.some((de) => de.user_id === userId),
  );
  return { suyas, conTareas };
}

export function cuantasLleva(pulso: Pulso | undefined, userId: number): number | null {
  if (!pulso) return null;
  return pulso.personas?.find(({ user_id }) => user_id === userId)?.ofertas ?? 0;
}

/** Quien puede quedarse una oferta: sigue en el equipo y su rol escribe. */
export const quienPuedeSeguir = (equipo: readonly OrganizationMember[], seVa: number) =>
  equipo.filter(({ user_id, role }) => user_id !== seVa && role !== "viewer");

/** Cada oferta, a quien menos lleve en ese momento. Es una propuesta: se cambia antes de guardar. */
export function proponerRelevo(
  pulso: Pulso,
  seVa: number,
  candidatos: readonly OrganizationMember[],
): Record<number, number> {
  const { suyas, conTareas } = loQueLleva(pulso, seVa);
  const carga = new Map(candidatos.map(({ user_id }) => [user_id, cuantasLleva(pulso, user_id) ?? 0]));
  const propuesta: Record<number, number> = {};
  for (const oferta of [...suyas, ...conTareas]) {
    // Las tareas sueltas se quedan con quien ya lleva la oferta, si puede.
    const responsable = oferta.responsable_user_id;
    const menosCargada = [...carga].sort((a, b) => a[1] - b[1])[0]?.[0];
    const sigue = responsable != null && carga.has(responsable) ? responsable : menosCargada;
    if (sigue == null) return {};
    propuesta[oferta.pursuit_id] = sigue;
    if (responsable === seVa) carga.set(sigue, (carga.get(sigue) ?? 0) + 1);
  }
  return propuesta;
}

/** Lo que viaja con la baja. Los mismos relevos, con la persona activa, la deshacen. */
export function relevosDe(pulso: Pulso, seVa: number, reparto: Readonly<Record<number, number>>): Relevo[] {
  const { suyas, conTareas } = loQueLleva(pulso, seVa);
  return [...suyas, ...conTareas].flatMap((oferta) => {
    const sigue = reparto[oferta.pursuit_id];
    if (sigue == null) return [];
    return {
      pursuit_id: oferta.pursuit_id,
      con_user_id: sigue,
      responsable: oferta.responsable_user_id === seVa,
      tarea_ids: oferta.tareas?.find(({ user_id }) => user_id === seVa)?.tarea_ids ?? [],
    };
  });
}

/** «Irene y Marta», para contar quién sigue con lo suyo. */
export function quienesSiguen(relevos: readonly Relevo[], equipo: readonly OrganizationMember[]): string {
  const ids = new Set(relevos.map(({ con_user_id }) => con_user_id));
  const nombres = equipo.filter(({ user_id }) => ids.has(user_id)).map(nombreCorto);
  return new Intl.ListFormat("es", { type: "conjunction" }).format(nombres);
}
