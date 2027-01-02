"use client";

/**
 * Cambiar la contraseña conociendo la actual (Mi perfil › Mi cuenta, CU-19).
 *
 * La API pide la actual, deja abierta esta sesión, cierra las demás y desactiva
 * las claves de API; el texto lo dice antes de enviar porque son efectos que se
 * notan fuera de esta pantalla (una integración que deja de funcionar).
 *
 * Validado con el esquema de `PasswordChangeRequest`: la política de la nueva
 * es la del alta. Si la actual es buena lo dice solo la API: su respuesta va en
 * ese campo, y cualquier otro fallo, en el aviso del formulario.
 */

import * as React from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { CampoContrasena } from "@/app/login/_components/campo-contrasena";
import { Aviso } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { cambioContrasenaFormulario } from "@/lib/forms/esquemas";
import { getErrorMessage } from "@/lib/query-feedback";
import { fallaLaActual, useCambiarContrasena } from "../../_hooks/use-cambio-contrasena";

const VACIO = { current_password: "", new_password: "", confirmacion: "" };

const CAMPOS = [
  { nombre: "current_password", etiqueta: "Contraseña actual", autoComplete: "current-password" },
  { nombre: "new_password", etiqueta: "Contraseña nueva", autoComplete: "new-password" },
  { nombre: "confirmacion", etiqueta: "Repite la contraseña nueva", autoComplete: "new-password" },
] as const;

export function CambioContrasena({ onCambiada }: { onCambiada: () => void }) {
  const cambiar = useCambiarContrasena();
  const [visible, setVisible] = React.useState(false);
  const id = React.useId();
  const form = useForm({ resolver: zodResolver(cambioContrasenaFormulario), defaultValues: VACIO });
  const errores = form.formState.errors;

  const enviar = form.handleSubmit(({ current_password, new_password }) => {
    cambiar.mutate(
      { current_password, new_password },
      {
        onSuccess: onCambiada,
        onError: (error) => {
          if (fallaLaActual(error))
            form.setError("current_password", { message: error.message }, { shouldFocus: true });
        },
      },
    );
  });

  return (
    <form onSubmit={enviar} noValidate className="max-w-sm space-y-3">
      <p className="text-tf-body text-muted-foreground text-pretty">
        Al cambiarla, esta sesión sigue abierta, se cierran las demás y tus claves de API personales dejan de valer. Te
        avisaremos por correo.
      </p>
      {CAMPOS.map(({ nombre, etiqueta, autoComplete }) => (
        <Field key={nombre} label={etiqueta} htmlFor={`${id}-${nombre}`} error={errores[nombre]?.message}>
          <CampoContrasena
            id={`${id}-${nombre}`}
            visible={visible}
            onAlternar={() => setVisible((v) => !v)}
            autoComplete={autoComplete}
            {...form.register(nombre)}
          />
        </Field>
      ))}
      <Button type="submit" disabled={cambiar.isPending}>
        {cambiar.isPending ? "Cambiando…" : "Cambiar contraseña"}
      </Button>
      {cambiar.error && !fallaLaActual(cambiar.error) && (
        <Aviso tone="danger">{getErrorMessage(cambiar.error, "accion")}</Aviso>
      )}
    </form>
  );
}
