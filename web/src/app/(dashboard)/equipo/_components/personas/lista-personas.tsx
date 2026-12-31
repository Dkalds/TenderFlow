"use client";

import type { OrganizationMember } from "@/hooks/use-organization";
import { cn } from "@/lib/utils";
import type { OrganizationInvitation } from "../../_hooks/use-invitations";
import { ROLE_LABELS } from "../../_lib/etiquetas";
import {
  cuantasLleva,
  deCorreo,
  type Elegida,
  esperaDe,
  inicial,
  nombreCompleto,
  ofertas,
  type Pulso,
  ROLES,
  TONO_ALTURA,
} from "../../_lib/personas";

/** El mismo equipo en renglones: para un equipo grande, o si no se quiere la isla. */
export function ListaPersonas({
  equipo,
  invitaciones,
  pulso,
  elegida,
  onElegir,
}: {
  equipo: readonly OrganizationMember[];
  invitaciones: readonly OrganizationInvitation[];
  pulso: Pulso | undefined;
  elegida: Elegida | null;
  onElegir: (elegida: Elegida) => void;
}) {
  return (
    <ul aria-label="Personas del equipo" className="space-y-1.5">
      {equipo.map((persona) => {
        const lleva = cuantasLleva(pulso, persona.user_id);
        return (
          <Renglon
            key={persona.user_id}
            letra={inicial(nombreCompleto(persona))}
            nombre={nombreCompleto(persona)}
            rol={persona.role}
            detalle={lleva == null ? "" : ofertas(lleva)}
            elegida={elegida?.persona === persona.user_id}
            onElegir={() => onElegir({ persona: persona.user_id })}
          />
        );
      })}
      {invitaciones.map((invitacion) => {
        const { texto, urgente } = esperaDe(invitacion);
        return (
          <Renglon
            key={`invitacion-${invitacion.id}`}
            letra={inicial(deCorreo(invitacion))}
            nombre={invitacion.email}
            rol={invitacion.role}
            detalle={`sin entrar, ${texto}`}
            espera
            urgente={urgente}
            elegida={elegida?.invitacion === invitacion.id}
            onElegir={() => onElegir({ invitacion: invitacion.id })}
          />
        );
      })}
    </ul>
  );
}

function Renglon({
  letra,
  nombre,
  rol,
  detalle,
  espera = false,
  urgente = false,
  elegida,
  onElegir,
}: {
  letra: string;
  nombre: string;
  rol: OrganizationMember["role"];
  detalle: string;
  espera?: boolean;
  urgente?: boolean;
  elegida: boolean;
  onElegir: () => void;
}) {
  return (
    <li>
      <button
        type="button"
        aria-pressed={elegida}
        onClick={onElegir}
        className={cn(
          "text-tf-body grid min-h-14 w-full cursor-pointer grid-cols-[2.5rem_minmax(0,1fr)] items-center gap-x-3 rounded-md px-3 py-1.5 text-left transition-colors md:grid-cols-[2.5rem_minmax(0,1fr)_9rem_11rem]",
          elegida ? "bg-rail-hover ring-rail-foreground/60 ring-1" : "bg-rail-hover/50 hover:bg-rail-hover",
        )}
      >
        <span
          aria-hidden="true"
          className={cn(
            "font-display row-span-2 grid size-10 place-items-center rounded-full font-semibold md:row-span-1",
            espera ? "border-2 border-dashed border-current" : "bg-rail-foreground text-rail",
            urgente && "text-sol",
          )}
        >
          {letra}
        </span>
        <span className="text-tf-lede truncate font-semibold">{nombre}</span>
        <span className="flex items-center gap-2 max-md:col-start-2">
          <span
            aria-hidden="true"
            className={cn("size-2.5 flex-none rounded-full", TONO_ALTURA[ROLES.indexOf(rol)].fondo)}
          />
          {ROLE_LABELS[rol]}
          <span className={cn("md:hidden", urgente && "text-sol")}>{detalle}</span>
        </span>
        <span className={cn("tf-tnum max-md:hidden", urgente && "text-sol")} aria-hidden="true">
          {detalle}
        </span>
      </button>
    </li>
  );
}
