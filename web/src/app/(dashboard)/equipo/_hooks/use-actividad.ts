"use client";

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { type Organization, useOrganizationMembers } from "@/hooks/use-organization";
import { useSession } from "@/lib/auth";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { personaDeUrl } from "../../direccion/_lib/actividad";
import { enElEquipo, nombreCorto, quienPuedeSeguir } from "../_lib/personas";
import { queEnsenar } from "../_lib/pulsos";
import { usePulsoEquipo } from "./use-pulso";

/** Lo que se acaba de hacer con una oferta, con su vuelta atrás si la tiene. */
export interface Hecho {
  oferta: number;
  texto: string;
  deshacer?: () => Promise<void>;
}

/** Qué ofertas se ven, cuál está abierta y qué se puede hacer con ella. */
export function useActividad(organizacion: Organization) {
  const { id, role } = organizacion;
  const yo = useSession().user?.user_id;
  const pulso = usePulsoEquipo(id);
  const miembros = useOrganizationMembers(id, { errorEnLinea: true });
  const pedida = personaDeUrl(useSearchParams().get("persona"));
  const [elegida, setElegida] = React.useState<{ oferta: number; dia?: number } | null>(null);
  const [hecho, setHecho] = React.useState<Hecho | null>(null);

  const equipo = enElEquipo(miembros.data ?? []);
  const persona = equipo.find(({ user_id }) => user_id === pedida);
  const ofertas = pulso.data ? queEnsenar(pulso.data, persona?.user_id ?? null) : [];
  // Se busca entre todas: con el filtro puesto, la que se acaba de pasar ya no está entre las suyas.
  const oferta = pulso.data?.ofertas?.find(({ pursuit_id }) => pursuit_id === elegida?.oferta) ?? ofertas[0];
  const momentos = oferta?.momentos ?? [];
  const marcado = oferta && oferta.pursuit_id === elegida?.oferta ? elegida.dia : undefined;

  return {
    yo,
    pulso,
    equipo,
    persona,
    quien: persona ? nombreCorto(persona) : null,
    ofertas,
    oferta,
    /** El movimiento que cuenta la ficha: el elegido o, de entrada, el último. */
    momento: momentos.find(({ dia }) => dia === marcado) ?? momentos.at(-1),
    /** Quien solo mira no pregunta ni pasa ofertas: la API se lo rechazaría. */
    puedeMover: role !== "viewer",
    candidatos: oferta ? quienPuedeSeguir(equipo, oferta.responsable_user_id ?? 0) : [],
    hecho: hecho && hecho.oferta === oferta?.pursuit_id ? hecho : null,
    elegir: (nueva: number, dia?: number) => {
      setElegida({ oferta: nueva, dia });
      setHecho(null);
    },
    /** Deja abierta la que se está moviendo aunque cambie de sitio en la lista. */
    fijar: (esta: number) => setElegida((antes) => (antes?.oferta === esta ? antes : { oferta: esta })),
    /** Lo último que se le hizo es justo esto: la ficha deja el día que se miraba. */
    anotar: (nuevo: Hecho | null) => {
      if (nuevo) setElegida({ oferta: nuevo.oferta });
      setHecho(nuevo);
    },
    filtrar: (userId: number | null) => {
      const query = queryActual();
      if (userId == null) query.delete("persona");
      else query.set("persona", String(userId));
      reemplazarQuery(query);
      setElegida(null);
      setHecho(null);
    },
  };
}

export type Actividad = ReturnType<typeof useActividad>;
