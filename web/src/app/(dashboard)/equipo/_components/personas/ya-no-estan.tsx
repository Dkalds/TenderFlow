"use client";

import type { OrganizationMember } from "@/hooks/use-organization";
import { STATUS_LABELS } from "../../_lib/etiquetas";
import { hastaCuando, inicial, nombreCompleto, yaNoEstan } from "../../_lib/personas";
import { ENLACE } from "./ficha-persona";

/** Quien estuvo en el equipo. Volver es recuperar su acceso con el rol que tenía. */
export function YaNoEstan({
  miembros,
  puedeReadmitir,
  ocupada,
  onReadmitir,
}: {
  miembros: readonly OrganizationMember[];
  puedeReadmitir: (persona: OrganizationMember) => boolean;
  ocupada: boolean;
  onReadmitir: (persona: OrganizationMember) => void;
}) {
  const fuera = yaNoEstan(miembros);
  if (fuera.length === 0) return null;
  return (
    <section aria-labelledby="ya-no-estan" className="min-w-0 flex-1 space-y-3">
      <h2 id="ya-no-estan" className="font-display text-tf-title font-semibold">
        Ya no están
      </h2>
      <ul>
        {fuera.map((persona) => (
          <li key={persona.user_id} className="text-tf-body flex min-h-11 items-center gap-3">
            <span
              aria-hidden="true"
              className="bg-secondary text-muted-foreground font-display grid size-9 flex-none place-items-center rounded-full font-semibold"
            >
              {inicial(nombreCompleto(persona))}
            </span>
            <span className="min-w-0 flex-1 truncate">
              {nombreCompleto(persona)}{" "}
              <span className="text-muted-foreground">
                {persona.status === "revoked" ? hastaCuando(persona) : STATUS_LABELS[persona.status].toLowerCase()}
              </span>
            </span>
            {puedeReadmitir(persona) ? (
              <button
                type="button"
                disabled={ocupada}
                onClick={() => onReadmitir(persona)}
                aria-label={`Readmitir a ${nombreCompleto(persona)}`}
                className={`${ENLACE} min-h-11 flex-none cursor-pointer disabled:opacity-50`}
              >
                Readmitir
              </button>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
