"use client";

/** Lo que comparten los formularios de obligaciones: importe, próxima revisión y pie. */
import * as React from "react";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useActiveOrganizationId, useOrganizationMembers } from "@/hooks/use-organization";
import { numeroDeTexto } from "@/lib/forms/valores";
import { diaISO } from "@/lib/utils";

const SIN_ASIGNAR = "sin-asignar";
const CON_MILES = /^\d{1,3}(\.\d{3})+(,\d+)?$/;
const ERROR_IMPORTE = "Escribe un importe en euros: solo cifras, sin signo negativo.";

/** La próxima revisión: cuándo y quién. */
export interface Proxima {
  proxima_revision: string | null;
  responsable_user_id: number | null;
}

export const SIN_PROXIMA: Proxima = { proxima_revision: null, responsable_user_id: null };

/** Lo que se manda: sin fecha no se le asigna a nadie, aunque el campo lo recuerde. */
export function proximaAEnviar(proxima: Proxima): Proxima {
  return proxima.proxima_revision ? proxima : SIN_PROXIMA;
}

/**
 * El importe escrito; `undefined` si no se entiende y `null` si está vacío.
 * «1.500» son mil quinientos: `numeroDeTexto` lee ese punto como decimal, y una
 * penalización de 1,5 € no la discutiría nadie.
 */
function importeDe(texto: string): number | null | undefined {
  const limpio = texto.trim();
  if (!limpio) return null;
  const importe = numeroDeTexto(CON_MILES.test(limpio) ? limpio.replaceAll(".", "") : limpio);
  return importe == null || importe < 0 ? undefined : importe;
}

/** El estado de un campo de importe opcional. `leer` marca el error si no vale. */
export function useImporte(inicial?: number | null) {
  const [texto, setTexto] = React.useState(inicial?.toString().replace(".", ",") ?? "");
  const [error, setError] = React.useState<string | null>(null);
  return {
    texto,
    error,
    escribir: (valor: string) => {
      setTexto(valor);
      setError(null);
    },
    leer: () => {
      const importe = importeDe(texto);
      if (importe === undefined) setError(ERROR_IMPORTE);
      return importe;
    },
  };
}

export function CampoImporte({
  label,
  hint,
  importe,
}: {
  label: string;
  hint: string;
  importe: ReturnType<typeof useImporte>;
}) {
  const id = React.useId();
  return (
    <Field label={label} htmlFor={id} error={importe.error} hint={hint}>
      <Input
        id={id}
        inputMode="decimal"
        value={importe.texto}
        onChange={(event) => importe.escribir(event.target.value)}
      />
    </Field>
  );
}

/** Fecha de la próxima revisión y, con fecha, quién la hace. */
export function CamposProxima({
  valor,
  onChange,
  hint,
}: {
  valor: Proxima;
  onChange: (valor: Proxima) => void;
  hint?: string;
}) {
  const { data: miembros } = useOrganizationMembers(useActiveOrganizationId() ?? null);
  const fechaId = React.useId();
  const quienId = React.useId();
  // Quien la llevaba puede haber salido del equipo, y el servidor no la acepta.
  const yaNoEsta =
    valor.responsable_user_id != null &&
    miembros != null &&
    !miembros.some((miembro) => miembro.user_id === valor.responsable_user_id);
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="Próxima revisión" htmlFor={fechaId} hint={hint}>
        <Input
          id={fechaId}
          type="date"
          min={diaISO()}
          value={valor.proxima_revision ?? ""}
          onChange={(event) => onChange({ ...valor, proxima_revision: event.target.value || null })}
        />
      </Field>
      {valor.proxima_revision && (
        <Field
          label="Quién la revisa"
          htmlFor={quienId}
          error={yaNoEsta ? "Quien la llevaba ya no está en el equipo. Elige a otra persona." : null}
        >
          <Select
            value={valor.responsable_user_id ? String(valor.responsable_user_id) : SIN_ASIGNAR}
            onValueChange={(elegido) =>
              onChange({
                ...valor,
                responsable_user_id: elegido === SIN_ASIGNAR ? null : Number(elegido),
              })
            }
          >
            <SelectTrigger id={quienId}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={SIN_ASIGNAR}>Sin asignar</SelectItem>
              {miembros?.map((miembro) => (
                <SelectItem key={miembro.user_id} value={String(miembro.user_id)}>
                  {miembro.display_name ?? miembro.email ?? `Usuario ${miembro.user_id}`}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
      )}
    </div>
  );
}

export function AccionesFormulario({
  guardando,
  etiqueta,
  onCancelar,
  disabled = false,
}: {
  guardando: boolean;
  etiqueta: string;
  onCancelar: () => void;
  disabled?: boolean;
}) {
  return (
    <div className="flex flex-wrap gap-2">
      <Button type="submit" size="sm" disabled={guardando || disabled}>
        {guardando ? "Guardando…" : etiqueta}
      </Button>
      <Button type="button" size="sm" variant="ghost" onClick={onCancelar}>
        Cancelar
      </Button>
    </div>
  );
}
