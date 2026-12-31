"use client";

/**
 * Quitar el segundo paso. Pide un código aunque la sesión sea reciente (la API
 * lo exige): sin él, quien se sentara delante de un navegador abierto lo
 * quitaría sin el móvil. Vale también uno de recuperación, que es justo lo que
 * tiene quien perdió el móvil.
 */

import * as React from "react";
import { Aviso } from "@/components/console/panel";
import { AvisoReautenticacion } from "@/components/console/aviso-reautenticacion";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { pideReautenticacion } from "@/lib/reautenticacion";
import { useQuitarSegundoFactor } from "../../_hooks/use-segundo-factor";
import {
  codigoDeRecuperacionValido,
  codigoTotpValido,
  limpiarCodigo,
  mensajeDelSegundoFactor,
} from "../../_lib/segundo-factor";

export function SegundoFactorQuitar({ onQuitado }: { onQuitado: () => void }) {
  const quitar = useQuitarSegundoFactor();
  const [codigo, setCodigo] = React.useState("");
  const id = React.useId();
  const limpio = limpiarCodigo(codigo);
  const valido = codigoTotpValido(limpio) || codigoDeRecuperacionValido(limpio);

  return (
    <div className="space-y-3">
      <p className="text-tf-body text-muted-foreground max-w-[62ch] text-pretty">
        Tu cuenta volverá a abrirse sin el móvil. Para confirmarlo, escribe el código que te da la app o uno de tus
        códigos de recuperación, que quedará gastado.
      </p>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(evento) => {
          evento.preventDefault();
          if (valido) quitar.mutate(limpio, { onSuccess: onQuitado });
        }}
      >
        <Field label="Código de la app o de recuperación" htmlFor={`${id}-codigo`}>
          <Input
            id={`${id}-codigo`}
            value={codigo}
            onChange={(evento) => setCodigo(evento.target.value)}
            autoComplete="one-time-code"
            maxLength={24}
            className="w-56 font-mono"
          />
        </Field>
        <Button type="submit" variant="destructive" disabled={!valido || quitar.isPending}>
          Confirmar y quitar
        </Button>
      </form>
      {quitar.error &&
        (pideReautenticacion(quitar.error) ? (
          <AvisoReautenticacion accion="quitar el segundo paso" />
        ) : (
          <Aviso tone="danger">{mensajeDelSegundoFactor(quitar.error)}</Aviso>
        ))}
    </div>
  );
}
