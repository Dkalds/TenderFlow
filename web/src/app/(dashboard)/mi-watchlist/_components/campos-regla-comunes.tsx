"use client";

/**
 * Los seis campos base compartidos entre el alta rápida (`nueva-regla-card.tsx`)
 * y el panel de edición (`rule-form-fields.tsx`): palabra clave, tecnología,
 * CPV, importe mínimo, comunidad autónoma y frecuencia de notificación. Más las
 * parejas de dos de ellos, importe máximo y provincia, que son solo del panel.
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
import { nombreTecnologia } from "@/lib/tecnologias";
import { foldText } from "@/lib/utils";
import { FREQ_NOTE, FREQ_OPTIONS, ccaaLabel } from "../_hooks/watchlist-rule-options";
import type { Frequency, ProvinciaDeFiltro } from "../_hooks/watchlist-rule-types";

/** Valor centinela del selector de CCAA para «Todas» (Radix Select no admite `""`). */
export const TODAS_CCAA = "__all__";

/** Valor de un `Select` que significa «sin filtro». Radix no admite `""`. */
export const SIN_FILTRO = "__any__";

type PropsCampoInput = Omit<React.ComponentProps<typeof Input>, "id" | "placeholder" | "type"> & {
  id: string;
  error?: string;
};

export function CampoPalabraClave({ id, error, ...inputProps }: PropsCampoInput) {
  return (
    <Field label="Palabra clave" htmlFor={id} error={error}>
      <Input id={id} placeholder="p. ej. SAP, infraestructura…" {...inputProps} />
    </Field>
  );
}

export function CampoTecnologia({
  id,
  value,
  onValueChange,
  tecnologiaList,
}: {
  id: string;
  value: string;
  onValueChange: (value: string) => void;
  /** Catálogo de `/meta/filters`; vacío mientras carga o si la API falla. */
  tecnologiaList: string[];
}) {
  // Un valor que el catálogo no trae todavía (el del prefill) se ofrece igual:
  // un `Select` con un valor sin opción se pinta vacío y parece «Cualquiera».
  const opciones = value && !tecnologiaList.includes(value) ? [...tecnologiaList, value] : tecnologiaList;
  return (
    <Field label="Tecnología" htmlFor={id}>
      <Select value={value || SIN_FILTRO} onValueChange={(v) => onValueChange(v === SIN_FILTRO ? "" : v)}>
        <SelectTrigger id={id}>
          <SelectValue placeholder="Cualquiera" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={SIN_FILTRO}>Cualquiera</SelectItem>
          {opciones.map((codigo) => (
            <SelectItem key={codigo} value={codigo}>
              {nombreTecnologia(codigo)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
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

export function CampoImporteMaximo({ id, error, ...inputProps }: PropsCampoInput) {
  return (
    <Field label="Importe máximo" htmlFor={id} error={error}>
      <Input id={id} type="number" placeholder="p. ej. 500000" {...inputProps} />
    </Field>
  );
}

/** ¿La provincia puede ir con esa comunidad? Sin una de las dos, o si el catálogo no la trae, sí. */
export function esDeLaComunidad(provincia: string, ccaa: string, provinciaList: ProvinciaDeFiltro[]): boolean {
  const suya = provinciaList.find((p) => p.nombre === provincia)?.ccaa;
  return !ccaa || !suya || foldText(suya) === foldText(ccaa);
}

export function CampoProvincia({
  id,
  value,
  onValueChange,
  ccaa,
  provinciaList,
}: {
  id: string;
  value: string;
  onValueChange: (value: string) => void;
  /** La comunidad elegida: solo se ofrecen sus provincias. */
  ccaa: string;
  /** Catálogo de `/meta/filters`; vacío mientras carga o si la API falla. */
  provinciaList: ProvinciaDeFiltro[];
}) {
  const opciones = provinciaList.map((p) => p.nombre).filter((p) => esDeLaComunidad(p, ccaa, provinciaList));
  // Igual que en `CampoTecnologia`: el valor guardado se ofrece siempre.
  if (value && !opciones.includes(value)) opciones.push(value);
  return (
    <Field label="Provincia" htmlFor={id}>
      <Select value={value || SIN_FILTRO} onValueChange={(v) => onValueChange(v === SIN_FILTRO ? "" : v)}>
        <SelectTrigger id={id}>
          <SelectValue placeholder="Todas" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={SIN_FILTRO}>Todas</SelectItem>
          {opciones.map((p) => (
            <SelectItem key={p} value={p}>
              {p}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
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
