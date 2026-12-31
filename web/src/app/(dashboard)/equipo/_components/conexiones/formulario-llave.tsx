"use client";

import * as React from "react";
import { zodResolver } from "@hookform/resolvers/zod";
import { Controller, useForm } from "react-hook-form";
import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { ERROR_CAMPO, ETIQUETA_CAMPO, Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useCrearClaveDeOrganizacion } from "@/hooks/use-ajustes";
import { claveDeOrganizacion } from "@/lib/forms/esquemas";
import { cn } from "@/lib/utils";
import { etiquetaPermiso, PERMISOS_OFRECIDOS, type PermisoDeClave } from "../../_lib/permisos-clave";
import { Pastilla } from "./formulario-conexion";

const DURA = [
  { dias: 90, label: "90 días" },
  { dias: 180, label: "180 días" },
  { dias: 365, label: "Un año" },
];
const VACIA = { name: "", scopes: ["data:read"] as PermisoDeClave[], expires_days: 180 };

export function FormularioLlave({
  organizationId,
  onCreada,
  onCerrar,
}: {
  organizationId: number;
  onCreada: (token: string) => void;
  onCerrar: () => void;
}) {
  const crear = useCrearClaveDeOrganizacion(organizationId);
  const form = useForm({ resolver: zodResolver(claveDeOrganizacion.esquema), defaultValues: VACIA });
  const { errors } = form.formState;
  const id = React.useId();
  const { setFocus } = form;
  React.useEffect(() => setFocus("name"), [setFocus]);
  const enviar = form.handleSubmit((valores) =>
    crear.mutate(valores, { onSuccess: ({ api_key: token }) => onCreada(token) }),
  );
  return (
    <form
      onSubmit={enviar}
      noValidate
      aria-label="Crear una llave"
      className={cn(SUPERFICIE_PANEL, "max-w-3xl space-y-4 p-4 md:p-5")}
    >
      <Field label="Para qué programa" htmlFor={`${id}-nombre`} error={errors.name?.message} className="max-w-sm">
        <Input id={`${id}-nombre`} placeholder="ERP" className="h-11 md:h-10" {...form.register("name")} />
      </Field>
      <Controller
        control={form.control}
        name="expires_days"
        render={({ field }) => (
          <fieldset>
            <legend className={cn(ETIQUETA_CAMPO, "mb-2")}>Cuánto dura</legend>
            <div className="flex flex-wrap gap-2">
              {DURA.map(({ dias, label }) => (
                <Pastilla key={dias} on={field.value === dias} onClick={() => field.onChange(dias)}>
                  {label}
                </Pastilla>
              ))}
            </div>
          </fieldset>
        )}
      />
      <Controller
        control={form.control}
        name="scopes"
        render={({ field }) => (
          <fieldset aria-describedby={errors.scopes ? `${id}-permisos` : undefined}>
            <legend className={cn(ETIQUETA_CAMPO, "mb-2")}>Qué puede abrir</legend>
            <div className="flex flex-wrap gap-2">
              {PERMISOS_OFRECIDOS.map((permiso) => {
                const on = field.value.includes(permiso);
                return (
                  <Pastilla
                    key={permiso}
                    on={on}
                    onClick={() =>
                      field.onChange(on ? field.value.filter((otro) => otro !== permiso) : [...field.value, permiso])
                    }
                  >
                    {etiquetaPermiso(permiso)}
                  </Pastilla>
                );
              })}
            </div>
            {errors.scopes ? (
              <p id={`${id}-permisos`} className={cn(ERROR_CAMPO, "mt-1.5")}>
                {errors.scopes.message}
              </p>
            ) : null}
          </fieldset>
        )}
      />
      <ErrorDeAccion error={crear.error} accion="crear la llave" />
      <div className="flex gap-2">
        <Button type="submit" className="h-11 md:h-10" disabled={crear.isPending}>
          {crear.isPending ? "Creando…" : "Crear la llave"}
        </Button>
        <Button type="button" variant="outline" className="h-11 md:h-10" disabled={crear.isPending} onClick={onCerrar}>
          Cancelar
        </Button>
      </div>
    </form>
  );
}
