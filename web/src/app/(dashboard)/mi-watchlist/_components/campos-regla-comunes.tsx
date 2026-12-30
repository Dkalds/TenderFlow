"use client";

/**
 * Los seis campos base compartidos entre el alta rápida (`formulario-nueva-regla.tsx`)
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
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { nombreTecnologia } from "@/lib/tecnologias";
import { FREQ_LABEL, FREQ_NOTE, ccaaLabel, esDeLaComunidad } from "../_hooks/watchlist-rule-options";
import type { Frequency, ProvinciaDeFiltro } from "../_hooks/watchlist-rule-types";

/** Valor de un `Select` que significa «sin filtro». Radix no admite `""`. */
const SIN_FILTRO = "__any__";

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

/** Un selector de la regla. La primera opción es «sin filtro» y en la regla se guarda como `""`. */
export function CampoSelector({
  label,
  id,
  hint,
  value,
  onValueChange,
  sinFiltro = "Cualquiera",
  opciones,
}: {
  label: string;
  id: string;
  hint?: string;
  value: string;
  onValueChange: (value: string) => void;
  sinFiltro?: string;
  opciones: { value: string; label: string }[];
}) {
  return (
    <Field label={label} htmlFor={id} hint={hint}>
      <Select value={value || SIN_FILTRO} onValueChange={(v) => onValueChange(v === SIN_FILTRO ? "" : v)}>
        <SelectTrigger id={id} {...ariaDeField(id, { hint: Boolean(hint) })}>
          <SelectValue placeholder={sinFiltro} />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={SIN_FILTRO}>{sinFiltro}</SelectItem>
          {opciones.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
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
  const codigos = value && !tecnologiaList.includes(value) ? [...tecnologiaList, value] : tecnologiaList;
  return (
    <CampoSelector
      label="Tecnología"
      id={id}
      value={value}
      onValueChange={onValueChange}
      opciones={codigos.map((codigo) => ({ value: codigo, label: nombreTecnologia(codigo) }))}
    />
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
      <Input id={id} inputMode="decimal" placeholder="p. ej. 100.000" {...inputProps} />
    </Field>
  );
}

export function CampoImporteMaximo({ id, error, ...inputProps }: PropsCampoInput) {
  return (
    <Field label="Importe máximo" htmlFor={id} error={error}>
      <Input id={id} inputMode="decimal" placeholder="p. ej. 500.000" {...inputProps} />
    </Field>
  );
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
    <CampoSelector
      label="Provincia"
      id={id}
      value={value}
      onValueChange={onValueChange}
      sinFiltro="Todas"
      opciones={opciones.map((p) => ({ value: p, label: p }))}
    />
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
    <CampoSelector
      label="Comunidad autónoma"
      id={id}
      value={value}
      onValueChange={onValueChange}
      sinFiltro="Todas"
      opciones={ccaaList.map((c) => ({ value: c, label: ccaaLabel(c) }))}
    />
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
          {Object.entries(FREQ_LABEL).map(([frecuencia, rotulo]) => (
            <SelectItem key={frecuencia} value={frecuencia}>
              {rotulo}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  );
}
