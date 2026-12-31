import { invitacion } from "@/lib/forms/esquemas";
import type { Invitadas, ResultadoInvitar } from "../_hooks/use-invitations";

const esCorreo = (trozo: string) => invitacion.esquema.shape.email.safeParse(trozo).success;

export interface CorreosLeidos {
  correos: string[];
  malEscritos: string[];
  /** Los de quien ya está en el equipo: invitarlos les cambiaría el rol. */
  dentro: string[];
}

/** De un texto pegado («Ana <ana@x.es>, luis@x.es»), los correos sin repetir, aparte los mal escritos y los del equipo. */
export function correosDe(texto: string, equipo: readonly { email?: string | null }[] = []): CorreosLeidos {
  const trozos = [...new Set(texto.toLowerCase().split(/[\s,;<>]+/))].filter((trozo) => trozo.includes("@"));
  const suyos = new Set(equipo.map(({ email }) => email?.toLowerCase()));
  return {
    correos: trozos.filter((trozo) => esCorreo(trozo) && !suyos.has(trozo)),
    malEscritos: trozos.filter((trozo) => !esCorreo(trozo)),
    dentro: trozos.filter((trozo) => suyos.has(trozo)),
  };
}

export const contarFallos = (fallos: ResultadoInvitar["fallos"]) =>
  fallos.map(({ correo, motivo }) => `No se pudo invitar a ${correo}: ${motivo}`).join(" ");

/** Suma otra tanda. De quien se repite vale lo último: el correo que no salía pudo salir después. */
export function sumarInvitadas(antes: Invitadas, ultima: Invitadas): Invitadas {
  const repetidos = new Set([...ultima.entran, ...ultima.invitados]);
  const siguen = (correos: string[]) => correos.filter((correo) => !repetidos.has(correo));
  return {
    entran: [...siguen(antes.entran), ...ultima.entran],
    invitados: [...siguen(antes.invitados), ...ultima.invitados],
    sinCorreo: [...siguen(antes.sinCorreo), ...ultima.sinCorreo],
  };
}

/** Lo que pasó con ellos: quién tiene un enlace en su correo, a quién no le llegó y quién está ya dentro. */
export function contarInvitadas({ entran, invitados, sinCorreo }: Invitadas): string {
  const enviadas = invitados.filter((correo) => !sinCorreo.includes(correo));
  const partes = [
    enviadas.length === 1
      ? `Invitación enviada a ${enviadas[0]}.`
      : enviadas.length
        ? `${enviadas.length} invitaciones enviadas.`
        : "",
    // Esperar no arregla una dirección que rebota: por eso manda a comprobarla antes.
    sinCorreo.length
      ? `La invitación está creada, pero el correo no salió para ${sinCorreo.join(", ")}. Comprueba la dirección: si está bien, prueba más tarde con «Reenviar» en su ficha de Personas; si sigue sin salir, invita a esa persona con otro correo.`
      : "",
    entran.length === 1
      ? `${entran[0]} ya tenía cuenta: está en el equipo.`
      : entran.length
        ? `${entran.length} ya tenían cuenta: están en el equipo.`
        : "",
  ];
  return partes.filter(Boolean).join(" ");
}
