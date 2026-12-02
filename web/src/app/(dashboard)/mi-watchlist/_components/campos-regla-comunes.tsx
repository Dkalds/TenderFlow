"use client";

/**
 * Los cinco campos base compartidos entre el alta rápida (`nueva-regla-card.tsx`)
 * y el panel de edición (`rule-form-fields.tsx`): palabra clave, CPV, importe
 * mínimo, comunidad autónoma y frecuencia de notificación.
 *
 * Cada formulario conserva su rejilla y su mecanismo de estado (register /
 * Controller en el alta rápida; estado controlado en el panel de edición),
 * pero etiquetas, placeholders, notas de ayuda y opciones viven en un único
 * sitio para que no puedan divergir.
 */

import type * as React from "react";
import { Field, ariaDeField } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { FREQ_NOTE, FREQ_OPTIONS, ccaaLabel } from "../_hooks/watchlist-rule-options";
import type { Frequency } from "../_hooks/watchlist-rule-types";

/** Valor centinela del selector de CCAA para «Todas» (Radix Select no admite `""`). */
export const TODAS_CCAA = "__all__";

type PropsCampoInput = Omit<React.ComponentProps<typeof Input>, "id" | "placeholder" | "type"> & {
  id: string;
  error?: string;
};

export function CampoPalabraClave({
  id,
  obligatorio = false,
  error,
  ...inputProps
}: PropsCampoInput & { obligatorio?: boolean }) {
  return (
    <Field label={obligatorio ? "Palabra clave *" : "Palabra clave"} htmlFor={id} error={error}>
      <Input id={id} placeholder="p. ej. SAP, infraestructura…" {...inputProps} />
    </Field>
  );
}

export function CampoCpv({ id, error, ...inputProps }: PropsCampoInput) {
  return (
    <Field label="Filtro CPV" htmlFor={id} error={error}>
      <Input id={id} placeholder="p. ej. 72000000" {...inputProps} />
    </Field>
  );
}

export function CampoImporteMinimo({ id, error, ...inputProps }: PropsCampoInput) {
  return (
    <Field label="Importe mínimo" htmlFor={id} error={error}>
      <Input id={id} type="number" placeholder="p. ej. 100000" {...inputProps} />
    </Field>
  );
}

export function CampoCcaa({
  id,
  value,
  onValueChange,
  ccaaList,
}: {
  id: string;
  value: string;
  onValueChange: (value: string) => void;
  ccaaList: string[];
}) {
  return (
    <Field label="Comunidad autónoma" htmlFor={id}>
      <Select
        value={value || TODAS_CCAA}
        onValueChange={(v) => onValueChange(v === TODAS_CCAA ? "" : v)}
      >
        <SelectTrigger id={id}>
          <SelectValue placeholder="Todas" />
        </SelectTrigger>
        <SelectContent>
          {ccaaList.map((c) => (
            <SelectItem key={c} value={c}>
              {ccaaLabel(c)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  );
}

export function CampoFrecuencia({
  id,
  value,
  onValueChange,
}: {
  id: string;
  value: Frequency;
  onValueChange: (value: Frequency) => void;
}) {
  return (
    <Field label="Frecuencia de notificación" htmlFor={id} hint={FREQ_NOTE}>
      <Select value={value} onValueChange={(v) => onValueChange(v as Frequency)}>
        <SelectTrigger id={id} {...ariaDeField(id, { hint: true })}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {FREQ_OPTIONS.map((f) => (
            <SelectItem key={f.value} value={f.value}>
              {f.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  );
}
