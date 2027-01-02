"use client";

import * as React from "react";
import {
  type Organization,
  type OrganizationMember,
  useOrganizationMembers,
  useUpdateOrganizationMember,
} from "@/hooks/use-organization";
import { useSession } from "@/lib/auth";
import { ROLE_LABELS, type RolAsignable } from "../_lib/etiquetas";
import {
  antesDeBajar,
  type Elegida,
  enElEquipo,
  nombreCorto,
  quienesSiguen,
  type Relevo,
  ROLES,
  rolesPosibles,
} from "../_lib/personas";
import { useOrganizationInvitations } from "./use-invitations";
import { usePulsoEquipo } from "./use-pulso";

interface Modo {
  invitar?: boolean;
  quitar?: number;
  /** Lo último que se hizo, sobre la ficha, con su vuelta atrás si la tiene. `aviso`: algo no salió. */
  dicho?: { texto: string; deshacer?: () => void; aviso?: boolean };
  /** Lo que se pierde con un cambio, antes de hacerlo. */
  pregunta?: { texto: string; si: () => void };
}

/** Quién hay, a quién se mira y lo que se puede cambiar de cada persona. */
export function usePersonas(organizacion: Organization, canManage: boolean) {
  const { id, is_personal: esPersonal } = organizacion;
  const yo = useSession().user?.user_id;
  // El fallo se pinta en la vista: sin toast además.
  const miembros = useOrganizationMembers(id, { errorEnLinea: true });
  const pendientes = useOrganizationInvitations(id, canManage && !esPersonal);
  const pulso = usePulsoEquipo(id);
  const cambiar = useUpdateOrganizationMember(id);
  const [elegida, setElegida] = React.useState<Elegida | null>(null);
  const [modo, setModo] = React.useState<Modo>({});

  const equipo = enElEquipo(miembros.data ?? []);
  // La que antes caduca, primero: es la que no puede quedarse fuera del dibujo.
  const invitaciones = [...(pendientes.data ?? [])].sort((a, b) => a.expires_at.localeCompare(b.expires_at));
  const invitacion = invitaciones.find((pendiente) => pendiente.id === elegida?.invitacion);
  const persona = equipo.find(({ user_id }) => user_id === elegida?.persona) ?? equipo[0];

  const rolesDe = (alguien: OrganizationMember) => rolesPosibles(organizacion.role, alguien, yo);
  // Quien mira no se quita: sale con «Salir de…», que pide confirmación.
  const sePuedeQuitar = (alguien: OrganizationMember) => alguien.user_id !== yo && rolesDe(alguien).length > 0;

  /** `false` si no se pudo: el aviso lo da el global de mutaciones. */
  const guardar = (cambio: Parameters<typeof cambiar.mutateAsync>[0]) =>
    cambiar.mutateAsync(cambio).then(
      () => true,
      () => false,
    );

  const ponerRol = async (alguien: OrganizationMember, role: RolAsignable) => {
    const { user_id, status, role: antes } = alguien;
    if (!(await guardar({ user_id, role, status }))) return;
    setElegida({ persona: user_id });
    setModo({
      dicho: {
        texto: `${nombreCorto(alguien)} pasa a ${ROLE_LABELS[role].toLowerCase()}.`,
        // Quien se baja a sí mismo ya no puede volver a subirse.
        deshacer: antes === "owner" || user_id === yo ? undefined : () => void ponerRol({ ...alguien, role }, antes),
      },
    });
  };

  const cambiarRol = (alguien: OrganizationMember, role: RolAsignable): Promise<void> | void => {
    const texto = antesDeBajar(alguien, role, alguien.user_id === yo);
    if (!texto) return ponerRol(alguien, role);
    setModo({ pregunta: { texto, si: () => void ponerRol(alguien, role) } });
  };

  const readmitir = async (alguien: OrganizationMember, relevos?: Relevo[]) => {
    const { user_id, role } = alguien;
    if (!(await guardar({ user_id, role, status: "active", relevos }))) return;
    setElegida({ persona: user_id });
    setModo({ dicho: { texto: `${nombreCorto(alguien)} vuelve a estar en el equipo.` } });
  };

  const quitar = async (alguien: OrganizationMember, relevos: Relevo[]) => {
    const { user_id, role } = alguien;
    if (!(await guardar({ user_id, role, status: "revoked", relevos }))) return;
    const siguen = quienesSiguen(relevos, equipo);
    setElegida(null);
    setModo({
      dicho: {
        texto: `${nombreCorto(alguien)} ya no está.${siguen ? ` Lo suyo sigue con ${siguen}.` : ""}`,
        // Los mismos relevos, con la persona activa, devuelven cada oferta.
        deshacer: () => void readmitir(alguien, relevos),
      },
    });
  };

  /** Lo que pasa al soltar a alguien en una altura de la isla; `null` es el agua. */
  const soltar = (alguien: OrganizationMember, altura: number | null): Promise<void> | void => {
    setElegida({ persona: alguien.user_id });
    if (altura == null) return setModo(sePuedeQuitar(alguien) ? { quitar: alguien.user_id } : {});
    const role = ROLES[altura];
    if (role === alguien.role) return setModo({});
    if (role === "owner")
      return setModo({ dicho: { texto: "La cima es de una sola persona. Para cederla, traspasa la propiedad." } });
    if (!rolesDe(alguien).includes(role))
      return setModo({ dicho: { texto: "Solo quien tiene la propiedad nombra administradores." } });
    return cambiarRol(alguien, role);
  };

  return {
    yo,
    miembros,
    pendientes,
    pulso,
    equipo,
    invitaciones,
    invitacion,
    persona,
    seVa: equipo.find(({ user_id }) => user_id === modo.quitar),
    /** Lo marcado: lo que se eligió o, de entrada, la primera persona. */
    marcada: invitacion ? { invitacion: invitacion.id } : persona ? { persona: persona.user_id } : null,
    elegir: (nueva: Elegida) => {
      setElegida(nueva);
      setModo({});
    },
    modo,
    setModo,
    /** Contar cómo acabó algo sin cerrar lo que se haya abierto entre medias, ni quitar su «Deshacer». */
    decir: (texto: string, aviso: boolean, invitar?: boolean) =>
      setModo((ahora) => ({
        ...ahora,
        invitar: invitar ?? ahora.invitar,
        dicho: ahora.dicho?.deshacer
          ? { ...ahora.dicho, texto: `${texto} ${ahora.dicho.texto}`, aviso }
          : { texto, aviso },
      })),
    /** Seguir mirando la misma invitación, que al reenviarla cambia de id. */
    renovar: (vieja: number, nueva: number) =>
      setElegida((ahora) => (ahora?.invitacion === vieja ? { invitacion: nueva } : ahora)),
    ocupada: cambiar.isPending,
    rolesDe,
    sePuedeQuitar,
    cambiarRol,
    quitar,
    readmitir,
    soltar,
  };
}

export type Personas = ReturnType<typeof usePersonas>;
