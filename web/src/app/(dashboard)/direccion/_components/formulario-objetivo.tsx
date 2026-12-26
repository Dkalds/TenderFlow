"use client";

/** Fijar, cambiar o quitar el objetivo anual (`OrganizationSettings.objetivo_anual_eur`). */
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import { numeroDeTexto } from "@/lib/forms/valores";
import { toast } from "@/lib/toast";
import { formatCurrency } from "@/lib/utils";

/** El tope del DTO (`le=1e12`). */
const MAXIMO = 1e12;

/** «1.500.000» se escribe así en español: son miles, no decimales. */
export function importeDeObjetivo(texto: string): number | null {
  const limpio = texto.trim().replace(/€$/, "").trim();
  return numeroDeTexto(/^\d{1,3}(\.\d{3})+(,\d+)?$/.test(limpio) ? limpio.replaceAll(".", "") : limpio);
}

export function FormularioObjetivo({
  organizationId,
  anio,
  actual,
  onCerrar,
}: {
  organizationId: number;
  anio: number;
  actual: number | null;
  onCerrar: () => void;
}) {
  const id = React.useId();
  const [texto, setTexto] = React.useState(actual != null ? String(actual).replace(".", ",") : "");
  const guardar = useUpdateOrganizationSettings(organizationId);
  // Lo ha abierto un botón: el foco sigue a donde se escribe.
  const campo = React.useRef<HTMLInputElement>(null);
  React.useEffect(() => campo.current?.focus(), []);
  const importe = importeDeObjetivo(texto);
  const vacio = texto.trim() === "";
  const valido = importe != null && importe > 0 && importe <= MAXIMO;

  const enviar = async (objetivo: number | null) => {
    try {
      await guardar.mutateAsync({ objetivo_anual_eur: objetivo });
      toast.success(objetivo == null ? "Objetivo quitado" : "Objetivo guardado");
      onCerrar();
    } catch {
      // El aviso lo da el global de mutaciones, con el `meta.errorTitle` del hook.
    }
  };

  return (
    <form
      className="mt-3 max-w-sm space-y-3"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (valido) void enviar(importe);
      }}
    >
      <Field
        label="Importe adjudicado que quieres ganar al año (€)"
        htmlFor={id}
        // El importe leído, a la vista: «1.500» y «1.500.000» no pueden confundirse.
        hint={valido ? `${formatCurrency(importe)} al año, desde ${anio}` : "Por ejemplo, 1.500.000"}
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
