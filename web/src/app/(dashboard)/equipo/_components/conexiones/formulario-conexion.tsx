"use client";

import * as React from "react";
import { zodResolver } from "@hookform/resolvers/zod";
import { Controller, useForm, useWatch } from "react-hook-form";
import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { Button } from "@/components/ui/button";
import { ERROR_CAMPO, ETIQUETA_CAMPO, Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useCreateWebhook, useUpdateWebhook, useWebhookEventTypes, type WebhookOut } from "@/hooks/use-webhooks";
import { ApiError } from "@/lib/api-client";
import { webhook } from "@/lib/forms/esquemas";
import { cn } from "@/lib/utils";
import {
  avisosOfrecidos,
  desplegar,
  type Formato,
  nombreAviso,
  PRINCIPALES,
  PROGRAMAS,
  TODO,
} from "../../_lib/conexiones";
import { ENLACE } from "../personas/ficha-persona";

const FORMATOS = Object.keys(PROGRAMAS) as Formato[];
const NUEVA = { name: "Slack", url: "", formato: "slack_blocks" as Formato, event_types: PRINCIPALES.slice(0, 2) };

/** Una pastilla que se enciende y se apaga. */
export function Pastilla({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={cn(
        "text-tf-body min-h-11 cursor-pointer rounded-md border px-3 py-1.5 text-left font-medium transition-colors md:min-h-9",
        on
          ? "bg-primary border-primary text-primary-foreground hover:bg-primary-solid-hover"
          : "bg-card border-input hover:bg-muted",
      )}
    >
      {children}
    </button>
  );
}

/** Conectar un programa o cambiar uno que ya está. */
export function FormularioConexion({
  organizationId,
  conexion,
  onHecho,
  onCerrar,
}: {
  organizationId: number;
  conexion?: WebhookOut;
  /** La conexión ya guardada y, si es nueva y quien la recibe comprueba la firma, su clave. */
  onHecho: (id: number, nombre: string, secreto: string | null) => void;
  /** Sin ella no hay a dónde volver: es la primera. */
  onCerrar?: () => void;
}) {
  const id = React.useId();
  const validos = useWebhookEventTypes();
  const crear = useCreateWebhook();
  const cambiar = useUpdateWebhook(organizationId);
  const form = useForm({
    resolver: zodResolver(webhook.esquema),
    defaultValues: conexion
      ? {
          name: conexion.name ?? "",
          url: conexion.url,
          formato: conexion.formato,
          event_types: desplegar(conexion.event_types),
        }
      : NUEVA,
  });
  // Al cambiar una, el botón que la abrió ya no está: el foco pasa a su dirección.
  const { setFocus } = form;
  const cambia = Boolean(conexion);
  React.useEffect(() => {
    if (cambia) setFocus("url");
  }, [cambia, setFocus]);
  const { errors, dirtyFields, isSubmitting } = form.formState;
  const elegido = useWatch({ control: form.control, name: "formato" });
  const programa = PROGRAMAS[elegido];
  const fallo = crear.error ?? cambiar.error;

  const elegirPrograma = (formato: Formato) => {
    // El nombre propuesto sigue al programa; el que se haya escrito, no.
    const { name } = form.getValues();
    if (!conexion && Object.values(PROGRAMAS).some(({ nombre }) => nombre === name || !name))
      form.setValue("name", formato === "json" ? "" : PROGRAMAS[formato].nombre);
    form.setValue("formato", formato, { shouldDirty: true });
  };

  const enviar = form.handleSubmit(async (valores) => {
    try {
      if (conexion) {
        // Solo lo tocado: una suscripción a una familia entera no se cambia por sus avisos de hoy sin querer.
        const { event_types: avisos, ...resto } = valores;
        await cambiar.mutateAsync({
          id: conexion.id,
          ...resto,
          ...(dirtyFields.event_types ? { event_types: avisos } : {}),
        });
        onHecho(conexion.id, valores.name, null);
        onCerrar?.();
        return;
      }
      const creada = await crear.mutateAsync({ ...valores, organization_id: organizationId });
      onHecho(creada.id, valores.name, valores.formato === "json" ? creada.secret : null);
    } catch (error) {
      // La API no manda avisos a cualquier sitio, y solo lo sabe ella: el error va a su campo, que
      // en un móvil puede quedar fuera de la vista. Lo demás lo pinta `ErrorDeAccion`.
      if (error instanceof ApiError && error.status === 422) {
        crear.reset();
        cambiar.reset();
        form.setError("url", { message: "Outvey no puede mandar avisos a esa dirección." }, { shouldFocus: true });
      }
    }
  });

  return (
    <form onSubmit={enviar} noValidate className="space-y-4">
      <h3 className="font-display text-tf-title font-semibold">
        {conexion ? `Cambiar ${conexion.name || "la conexión"}` : "¿Qué quieres conectar?"}
      </h3>
      <div role="group" aria-label="Programa" className="flex flex-wrap gap-2">
        {FORMATOS.map((formato) => (
          <Pastilla key={formato} on={elegido === formato} onClick={() => elegirPrograma(formato)}>
            {PROGRAMAS[formato].nombre}
          </Pastilla>
        ))}
      </div>
      <Field label={programa.enlace} htmlFor={`${id}-url`} hint={programa.ayuda} error={errors.url?.message}>
        <Input
          id={`${id}-url`}
          type="url"
          placeholder="https://"
          className="bg-card h-11 md:h-10"
          {...form.register("url")}
        />
      </Field>
      <Field label="Nombre" htmlFor={`${id}-nombre`} error={errors.name?.message}>
        <Input
          id={`${id}-nombre`}
          placeholder="CRM comercial"
          maxLength={100}
          className="bg-card h-11 md:h-10"
          {...form.register("name")}
        />
      </Field>
      <Controller
        control={form.control}
        name="event_types"
        render={({ field, fieldState }) => (
          <Avisos
            validos={validos.data}
            elegidos={field.value}
            error={fieldState.error?.message ?? null}
            onCambiar={field.onChange}
          />
        )}
      />
      <ErrorDeAccion error={fallo} accion={conexion ? "cambiar la conexión" : "conectar un programa"} />
      <div className="flex gap-2">
        <Button type="submit" className="h-11 flex-1" disabled={isSubmitting}>
          {conexion ? (isSubmitting ? "Guardando…" : "Guardar") : isSubmitting ? "Conectando…" : "Conectar y probar"}
        </Button>
        {onCerrar ? (
          <Button type="button" variant="outline" className="h-11" disabled={isSubmitting} onClick={onCerrar}>
            Cancelar
          </Button>
        ) : null}
      </div>
    </form>
  );
}

function Avisos({
  validos,
  elegidos,
  error,
  onCambiar,
}: {
  validos: readonly string[] | undefined;
  elegidos: readonly string[];
  error: string | null;
  onCambiar: (avisos: string[]) => void;
}) {
  const id = React.useId();
  // Mientras no se sepa cuáles sirve la API se enseñan los de siempre, que son los que se eligen casi todas las veces.
  const ofrecidos = validos ? avisosOfrecidos(validos) : PRINCIPALES;
  const resto = ofrecidos.filter((tipo) => !PRINCIPALES.includes(tipo));
  const [mas, setMas] = React.useState(() => elegidos.some((tipo) => tipo !== TODO && !PRINCIPALES.includes(tipo)));
  const pastilla = (tipo: string) => (
    <Pastilla
      key={tipo}
      on={elegidos.includes(tipo)}
      onClick={() =>
        onCambiar(
          elegidos.includes(tipo)
            ? elegidos.filter((otro) => otro !== tipo)
            : [...elegidos.filter((otro) => otro !== TODO), tipo],
        )
      }
    >
      {nombreAviso(tipo)}
    </Pastilla>
  );
  return (
    <fieldset aria-describedby={error ? id : undefined} className="space-y-2">
      <legend className={cn(ETIQUETA_CAMPO, "mb-2")}>Avisar cuando</legend>
      <div className="flex flex-wrap gap-2">
        {ofrecidos.filter((tipo) => PRINCIPALES.includes(tipo)).map(pastilla)}
        {mas ? resto.map(pastilla) : null}
        <Pastilla on={elegidos.includes(TODO)} onClick={() => onCambiar(elegidos.includes(TODO) ? [] : [TODO])}>
          Todo lo que pasa
        </Pastilla>
      </div>
      {resto.length ? (
        <button
          type="button"
          aria-expanded={mas}
          onClick={() => setMas(!mas)}
          className={cn(ENLACE, "diana-tactil cursor-pointer")}
        >
          {mas ? "Ver menos" : `Ver ${resto.length} avisos más`}
        </button>
      ) : null}
      {error ? (
        <p id={id} className={ERROR_CAMPO}>
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}
