"use client";

/**
 * Códigos de recuperación nuevos sin quitar el segundo paso. Pide el código de
 * la app y no uno de recuperación (la API lo exige): quien tuviera uno robado
 * no podría fabricarse diez más.
 */

import * as React from "react";
import { Aviso } from "@/components/console/panel";
import { AvisoReautenticacion } from "@/components/console/aviso-reautenticacion";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { pideReautenticacion } from "@/lib/reautenticacion";
import { useRegenerarCodigos } from "../../_hooks/use-segundo-factor";
import { codigoTotpValido, limpiarCodigo, mensajeDelSegundoFactor } from "../../_lib/segundo-factor";

export function SegundoFactorRegenerar({ onRegenerados }: { onRegenerados: (codigos: string[]) => void }) {
  const regenerar = useRegenerarCodigos();
  const [codigo, setCodigo] = React.useState("");
  const id = React.useId();
  const limpio = limpiarCodigo(codigo);
  const valido = codigoTotpValido(limpio);

  return (
    <div className="space-y-3">
      <p className="text-tf-body text-muted-foreground max-w-[62ch] text-pretty">
        Si perdiste tus códigos de recuperación o ya gastaste alguno, genera diez nuevos. Los que tienes dejarán de
        valer. Para confirmarlo, escribe el código que te da la app.
      </p>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(evento) => {
          evento.preventDefault();
          if (!valido) return;
          regenerar.mutate(limpio, { onSuccess: (respuesta) => onRegenerados(respuesta.recovery_codes) });
        }}
      >
        <Field label="Código de la app" htmlFor={`${id}-codigo`}>
          <Input
            id={`${id}-codigo`}
            value={codigo}
            onChange={(evento) => setCodigo(evento.target.value)}
            autoComplete="one-time-code"
            inputMode="numeric"
            maxLength={8}
            className="w-40 font-mono"
          />
        </Field>
        <Button type="submit" variant="outline" disabled={!valido || regenerar.isPending}>
          Generar códigos nuevos
        </Button>
      </form>
      {regenerar.error &&
        (pideReautenticacion(regenerar.error) ? (
          <AvisoReautenticacion accion="generar códigos de recuperación nuevos" />
        ) : (
          <Aviso tone="danger">{mensajeDelSegundoFactor(regenerar.error)}</Aviso>
        ))}
    </div>
  );
}
