"use client";

/** Fijar, cambiar o quitar el objetivo anual (`OrganizationSettings.objetivo_anual_eur`). */
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import { importeDeTexto, textoDeImporte } from "@/lib/forms/valores";
import { toast } from "@/lib/toast";
import { formatCurrency } from "@/lib/utils";

/** El tope del DTO (`le=1e12`). */
const MAXIMO = 1e12;

export function FormularioObjetivo({
  organizationId,
  anio,
  actual,
  cerrado = false,
  onCerrar,
}: {
  organizationId: number;
  anio: number;
  actual: number | null;
  /** El año ya acabó: guardar corrige el que tenía y no toca el vigente. */
  cerrado?: boolean;
  onCerrar: () => void;
}) {
  const id = React.useId();
  const [texto, setTexto] = React.useState(textoDeImporte(actual));
  const guardar = useUpdateOrganizationSettings(organizationId);
  // Lo ha abierto un botón: el foco sigue a donde se escribe.
  const campo = React.useRef<HTMLInputElement>(null);
  React.useEffect(() => campo.current?.focus(), []);
  const importe = importeDeTexto(texto);
  const vacio = texto.trim() === "";
  const valido = importe != null && importe > 0 && importe <= MAXIMO;

  const enviar = async (objetivo: number | null) => {
    try {
      await guardar.mutateAsync({ objetivo_anual_eur: objetivo, objetivo_anio: anio });
      toast.success(objetivo == null ? "Objetivo quitado" : "Objetivo guardado");
      onCerrar();
    } catch {
      // El aviso lo da el global de mutaciones, con el `meta.errorTitle` del hook.
    }
  };

  return (
    <form
      className="max-w-sm space-y-3"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (valido) void enviar(importe);
      }}
    >
      <Field
        label={cerrado ? `Lo que querías ganar en ${anio} (€)` : "Importe adjudicado que quieres ganar al año (€)"}
        htmlFor={id}
        // El importe leído, a la vista: «1.500» y «1.500.000» no pueden confundirse.
        hint={
          !valido
            ? "Por ejemplo, 1.500.000"
            : cerrado
              ? `${formatCurrency(importe)} en ${anio}. El de este año no cambia.`
              : `${formatCurrency(importe)} al año, desde ${anio}`
        }
        error={!vacio && !valido ? "Escribe un importe en euros mayor que cero." : null}
      >
        <Input
          id={id}
          inputMode="decimal"
          autoComplete="off"
          ref={campo}
          value={texto}
          onChange={(event) => setTexto(event.target.value)}
        />
      </Field>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" disabled={!valido || guardar.isPending}>
          {guardar.isPending ? "Guardando…" : "Guardar objetivo"}
        </Button>
        <Button type="button" variant="ghost" size="sm" onClick={onCerrar}>
          Cancelar
        </Button>
        {actual != null ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={guardar.isPending}
            onClick={() => void enviar(null)}
          >
            Quitar el objetivo
          </Button>
        ) : null}
      </div>
    </form>
  );
}
