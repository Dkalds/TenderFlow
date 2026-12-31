"use client";

import type { OrganizationMember } from "@/hooks/use-organization";
import { cn } from "@/lib/utils";
import { nombreCompleto, nombreCorto } from "../../_lib/personas";

/** Con más gente, las fichas ocuparían más que lo que filtran: se elige en una lista. */
const FICHAS = 9;

/** De quién se mira la actividad: de todo el equipo o de una persona. */
export function FiltroPersonas({
  equipo,
  persona,
  onElegir,
}: {
  equipo: readonly OrganizationMember[];
  persona: number | null;
  onElegir: (userId: number | null) => void;
}) {
  if (equipo.length <= 1) return null;
  if (equipo.length > FICHAS)
    return (
      <select
        aria-label="De quién"
        value={persona ?? ""}
        onChange={({ target }) => onElegir(target.value ? Number(target.value) : null)}
        className="border-input bg-rail text-campo h-11 w-full max-w-80 rounded-md border px-3 md:h-10"
      >
        <option value="">Todo el equipo</option>
        {equipo.map((alguien) => (
          <option key={alguien.user_id} value={alguien.user_id}>
            {nombreCompleto(alguien)}
          </option>
        ))}
      </select>
    );
  const fichas = [{ id: null as number | null, texto: "Todo el equipo" }].concat(
    equipo.map((alguien) => ({ id: alguien.user_id, texto: nombreCorto(alguien) })),
  );
  return (
    <div role="group" aria-label="De quién" className="flex flex-wrap gap-2">
      {fichas.map(({ id, texto }) => (
        <button
          key={id ?? "todos"}
          type="button"
          aria-pressed={persona === id}
          // Volver a pulsar a alguien lo suelta.
          onClick={() => onElegir(persona === id ? null : id)}
          className={cn(
            "text-tf-body h-11 max-w-full cursor-pointer truncate rounded-full px-4 font-semibold transition-colors md:h-9",
            persona === id
              ? "bg-rail-foreground text-rail"
              : "bg-rail-hover text-rail-foreground hover:ring-rail-muted hover:ring-1",
          )}
        >
          {texto}
        </button>
      ))}
    </div>
  );
}
