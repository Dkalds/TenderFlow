"use client";

/**
 * Datos con los que se rellenan el DEUC, la declaración responsable y la oferta
 * económica desde el kit de una oportunidad (CU-46).
 *
 * El DNI de quien firma no se pide ni se guarda: sale en blanco y marcado en
 * cada documento.
 */

import { Controller, useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { toast } from "@/lib/toast";
import { PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useOrganizationSettings, useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import type { Schemas } from "@/lib/api-types";
import { datosLicitador } from "@/lib/forms/esquemas";
import { PanelAnclado } from "./panel-anclado";

type DatosLicitador = Schemas["DatosLicitador"];
type CampoTexto = Exclude<keyof DatosLicitador, "pyme">;
type Valores = Record<CampoTexto, string> & { pyme: "" | "si" | "no" };

const CAMPOS: ReadonlyArray<{ campo: CampoTexto; etiqueta: string; tipo?: string; ancho?: string }> = [
  { campo: "domicilio", etiqueta: "Domicilio", ancho: "sm:col-span-2" },
  { campo: "persona_contacto", etiqueta: "Persona de contacto" },
  { campo: "telefono", etiqueta: "Teléfono", tipo: "tel" },
  { campo: "firmante_nombre", etiqueta: "Quién firma las ofertas" },
  { campo: "firmante_cargo", etiqueta: "Cargo de quien firma" },
  { campo: "email", etiqueta: "Correo para notificaciones", tipo: "email" },
];
const SIN_DECLARAR = "sin-declarar";

function valoresDe(datos: DatosLicitador | null | undefined): Valores {
  return {
    ...(Object.fromEntries(CAMPOS.map(({ campo }) => [campo, datos?.[campo] ?? ""])) as Record<CampoTexto, string>),
    pyme: datos?.pyme == null ? "" : datos.pyme ? "si" : "no",
  };
}

export function DatosLicitadorCard({ organizationId, canManage }: { organizationId: number; canManage: boolean }) {
  const { data, isLoading, error, refetch } = useOrganizationSettings(organizationId);
  return (
    <PanelAnclado id="datos-oferta" title="Datos para los documentos de la oferta">
      <p className="text-tf-meta text-muted-foreground mb-3 max-w-prose">
        Con ellos se rellenan el DEUC, la declaración responsable y la oferta económica desde el kit de cada
        oportunidad. Los ve todo el equipo. El DNI de quien firma no se guarda: se escribe en cada documento.
      </p>
      {isLoading ? (
        <Skeleton className="h-40 w-full" />
      ) : error || !data ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar los datos para los documentos"
          error={error ?? undefined}
          onRetry={() => void refetch()}
        />
      ) : (
        <Formulario
          key={JSON.stringify(data.datos_licitador ?? null)}
          organizationId={organizationId}
          datos={data.datos_licitador}
          canManage={canManage}
        />
      )}
    </PanelAnclado>
  );
}

function Formulario({
  organizationId,
  datos,
  canManage,
}: {
  organizationId: number;
  datos: DatosLicitador | null | undefined;
  canManage: boolean;
}) {
  const guardar = useUpdateOrganizationSettings(organizationId);
  const { register, control, handleSubmit, formState } = useForm<Valores>({
    resolver: zodResolver(datosLicitador.esquema),
    defaultValues: valoresDe(datos),
  });
  const id = (campo: string) => `licitador-${organizationId}-${campo}`;

  const onSubmit = handleSubmit(async ({ pyme, ...textos }) => {
    try {
      // Los vacíos los convierte la API en «sin dato».
      await guardar.mutateAsync({ datos_licitador: { ...textos, pyme: pyme === "" ? null : pyme === "si" } });
      toast.success("Datos guardados. Los documentos del kit ya los usan.");
    } catch {
      // El aviso lo da el global de mutaciones, con el meta.errorTitle del hook (D6).
    }
  });

  return (
    <form onSubmit={onSubmit} className="space-y-3" noValidate>
      <div className="grid gap-3 sm:grid-cols-2">
        {CAMPOS.map(({ campo, etiqueta, tipo, ancho }) => (
          <Field
            key={campo}
            label={etiqueta}
            htmlFor={id(campo)}
            error={formState.errors[campo]?.message}
            className={ancho}
          >
            <Input id={id(campo)} type={tipo} autoComplete="off" disabled={!canManage} {...register(campo)} />
          </Field>
        ))}
        <Field label="¿Es una pyme?" htmlFor={id("pyme")} hint="Microempresa, pequeña o mediana empresa.">
          <Controller
            control={control}
            name="pyme"
            render={({ field }) => (
              <Select
                value={field.value || SIN_DECLARAR}
                disabled={!canManage}
                onValueChange={(valor) => field.onChange(valor === SIN_DECLARAR ? "" : valor)}
              >
                <SelectTrigger id={id("pyme")} ref={field.ref} onBlur={field.onBlur}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={SIN_DECLARAR}>Sin declarar</SelectItem>
                  <SelectItem value="si">Sí</SelectItem>
                  <SelectItem value="no">No</SelectItem>
                </SelectContent>
              </Select>
            )}
          />
        </Field>
      </div>
      {canManage ? (
        <Button type="submit" size="sm" disabled={guardar.isPending || !formState.isDirty}>
          {guardar.isPending ? "Guardando…" : "Guardar datos"}
        </Button>
      ) : (
        <p className="text-tf-meta text-muted-foreground">Solo un propietario o un administrador puede cambiarlos.</p>
      )}
    </form>
  );
}
