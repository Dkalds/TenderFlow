"use client";

import { useState, type Ref } from "react";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { CampoContrasena } from "./campo-contrasena";

/** Lo que se dice cuando las dos no son iguales; no llega a la API. */
export const NO_COINCIDEN = "Las contraseñas no coinciden.";

/**
 * Contraseña nueva y su confirmación, para los dos destinos de un enlace del
 * correo: `/restablecer-contrasena` y `/verificar-correo`.
 *
 * El error es del formulario entero y lo pinta quien lo monta: `errorId` es su
 * id, y con él los dos campos quedan marcados y enlazados al aviso.
 */
export function CamposContrasenaNueva({
  etiqueta,
  password,
  onPassword,
  confirmation,
  onConfirmation,
  errorId,
  ref,
}: {
  etiqueta: string;
  password: string;
  onPassword: (valor: string) => void;
  confirmation: string;
  onConfirmation: (valor: string) => void;
  errorId?: string;
  /** El `<input>` de la contraseña, para devolverle el foco. */
  ref?: Ref<HTMLInputElement>;
}) {
  const [visible, setVisible] = useState(false);
  const conError = errorId ? true : undefined;

  return (
    <>
      <Field
        label={etiqueta}
        htmlFor="new-password"
        hint="Mínimo 10 caracteres, con mayúsculas, minúsculas y un número."
      >
        <CampoContrasena
          ref={ref}
          id="new-password"
          visible={visible}
          onAlternar={() => setVisible((v) => !v)}
          autoComplete="new-password"
          minLength={10}
          required
          value={password}
          onChange={(event) => onPassword(event.target.value)}
          aria-invalid={conError}
          aria-describedby={errorId}
        />
      </Field>
      <Field label="Confirmar contraseña" htmlFor="confirm-new-password">
        <Input
          id="confirm-new-password"
          type={visible ? "text" : "password"}
          autoComplete="new-password"
          required
          value={confirmation}
          onChange={(event) => onConfirmation(event.target.value)}
          aria-invalid={conError}
          aria-describedby={errorId}
        />
      </Field>
    </>
  );
}
