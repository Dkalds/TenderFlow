"use client";

import * as React from "react";
import { correosDe } from "../_lib/correos";
import { type OrganizationInvitation, type ResultadoInvitar, useInvitarVarias } from "./use-invitations";

/** El formulario de invitar: lo que no sale se queda escrito, para corregirlo. */
export function useFormCorreos(organizationId: number, equipo: readonly { email?: string | null }[]) {
  const [texto, setTexto] = React.useState("");
  const [revisar, setRevisar] = React.useState(false);
  const invitar = useInvitarVarias(organizationId);
  const leidos = correosDe(texto, equipo);
  const { correos, malEscritos } = leidos;

  /** `null` si no había ninguno que enviar. `quedan` dice si hay algo por corregir. */
  const enviar = async (
    role: OrganizationInvitation["role"],
  ): Promise<{ resultado: ResultadoInvitar; quedan: boolean } | null> => {
    setRevisar(true);
    if (!correos.length) return null;
    const resultado = await invitar.mutateAsync({ correos, role });
    const pendientes = [...resultado.fallos.map(({ correo }) => correo), ...malEscritos];
    setTexto(pendientes.join(", "));
    return { resultado, quedan: pendientes.length > 0 };
  };

  return {
    cuantos: correos.length,
    vacio: !texto.trim(),
    enviando: invitar.isPending,
    enviar,
    /** Lo que pinta `CampoCorreos`. */
    campo: {
      texto,
      leidos,
      revisar,
      // Al acabar se reescribe con lo que falló: lo tecleado entre medias se perdería.
      enviando: invitar.isPending,
      fallos: invitar.data?.fallos ?? [],
      onTexto: (nuevo: string) => {
        setTexto(nuevo);
        setRevisar(false);
      },
    },
  };
}
