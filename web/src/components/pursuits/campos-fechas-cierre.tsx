"use client";

/**
 * «Presentada el» y «Resuelta el»: las dos fechas de un cierre, editables.
 * Las usan el diálogo de cierre y la adjudicación detectada; la regla y la
 * propuesta están en `lib/fechas-cierre.ts`.
 */
import * as React from "react";

import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import type { FechasCierre } from "@/lib/fechas-cierre";
import { cn, diaISO } from "@/lib/utils";

export function CamposFechasCierre({
  fechas,
  onCambiar,
  error,
  publicada,
  disabled,
  className,
}: {
  fechas: FechasCierre;
  onCambiar: (cambio: Partial<FechasCierre>) => void;
  error?: string | null;
  /** La fecha de cierre propuesta es la de la adjudicación publicada. */
  publicada?: boolean;
  disabled?: boolean;
  className?: string;
}) {
  const id = React.useId();
  const hoy = diaISO();
  return (
    <div className={cn("grid gap-3 sm:grid-cols-2", className)}>
      <Field label="Presentada el" htmlFor={`${id}-presentacion`}>
        <Input
          id={`${id}-presentacion`}
          type="date"
          max={hoy}
          value={fechas.presentacion}
          disabled={disabled}
          onChange={(event) => onCambiar({ presentacion: event.target.value })}
        />
      </Field>
      <Field
        label="Resuelta el"
        htmlFor={`${id}-cierre`}
        hint={publicada ? "Propuesta: la adjudicación publicada." : undefined}
        error={error}
      >
        <Input
          id={`${id}-cierre`}
          type="date"
          max={hoy}
          value={fechas.cierre}
          disabled={disabled}
          onChange={(event) => onCambiar({ cierre: event.target.value })}
        />
      </Field>
    </div>
  );
}
