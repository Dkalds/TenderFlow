"use client";

import type { OrganizationRole } from "@/hooks/use-organization";
import { cn } from "@/lib/utils";
import { ROLE_LABELS, type RolAsignable } from "../../_lib/etiquetas";
import { PUEDE, ROLES, TONO_ALTURA } from "../../_lib/personas";

/** Cada peldaño entra un poco más, de la playa a la cima. */
const ENTRADA = ["", "ml-4 md:ml-5.5", "ml-8 md:ml-11", "ml-12 md:ml-16.5"];

/** Los roles como peldaños: cada uno puede lo suyo y lo de los de abajo. Se pulsa el que toca. */
export function EscaleraRoles({
  rol,
  posibles,
  inicial,
  ocupada = false,
  onElegir,
  sinCima = false,
}: {
  rol: OrganizationRole;
  /** A cuáles se puede cambiar; los demás solo se leen. */
  posibles: readonly RolAsignable[];
  inicial?: string;
  ocupada?: boolean;
  onElegir: (rol: RolAsignable) => void;
  /** En una invitación la propiedad no es una opción. */
  sinCima?: boolean;
}) {
  const peldanos = ROLES.map((clave, i) => ({ clave, i }))
    .slice(0, sinCima ? -1 : undefined)
    .reverse();
  return (
    <ul aria-label="Qué puede hacer" className="space-y-0.5">
      {peldanos.map(({ clave, i }) => {
        const actual = clave === rol;
        const asignable = clave !== "owner" && posibles.includes(clave) ? clave : null;
        const Peldano = asignable ? "button" : "div";
        return (
          <li key={clave} className={ENTRADA[i]}>
            <Peldano
              {...(asignable
                ? {
                    type: "button" as const,
                    "aria-pressed": actual,
                    disabled: ocupada,
                    onClick: () => (actual ? undefined : onElegir(asignable)),
                  }
                : actual && { "aria-current": "true" as const })}
              className={cn(
                "flex min-h-14 w-full items-center justify-between gap-3 rounded-md px-3.5 py-2 text-left",
                TONO_ALTURA[i].fondo,
                TONO_ALTURA[i].tinta,
                actual && "ring-foreground ring-offset-card relative ring-2 ring-offset-2",
                asignable && !actual && "cursor-pointer transition-[filter] hover:brightness-110 disabled:cursor-wait",
              )}
            >
              <span className="min-w-0">
                <span className="text-tf-body block font-semibold">{ROLE_LABELS[clave]}</span>
                <span className="text-tf-meta block">{PUEDE[clave]}</span>
              </span>
              {actual && inicial ? (
                <span
                  aria-hidden="true"
                  className="bg-rail-foreground text-rail text-tf-body grid size-8 flex-none place-items-center rounded-full font-semibold"
                >
                  {inicial}
                </span>
              ) : null}
            </Peldano>
          </li>
        );
      })}
    </ul>
  );
}
