"use client";

/**
 * Claves de API de la organización (Equipo › Integraciones, CU-41).
 *
 * Una clave personal muere con la cuenta que la creó: se apaga al cambiar la
 * contraseña o borrar la cuenta, y con ella la integración del CRM. Estas son
 * del equipo: siguen vivas cuando su autor se va —y se avisa, para rotarlas,
 * porque pudo quedarse una copia— y solo ven esta organización.
 *
 * Las filas y sus diálogos son los de Mi perfil: es la misma clave con otro dueño.
 */

import * as React from "react";
import { Plus } from "lucide-react";
import { Controller, useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { ERROR_CAMPO, ETIQUETA_CAMPO, Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { type ClaveDeOrganizacion, useClavesDeOrganizacion, useCrearClaveDeOrganizacion } from "@/hooks/use-ajustes";
import { claveDeOrganizacion } from "@/lib/forms/esquemas";
import { cn } from "@/lib/utils";
import { ClaveFila } from "../../mi-perfil/_components/cuenta/clave-fila";
import { SecretoNuevo } from "../../mi-perfil/_components/cuenta/secreto-nuevo";
import { etiquetaPermiso, PERMISOS_OFRECIDOS, type PermisoDeClave } from "../_lib/permisos-clave";

const CADUCIDADES = [
  { dias: 90, label: "90 días" },
  { dias: 180, label: "180 días" },
  { dias: 365, label: "Un año" },
] as const;

const VACIO = { name: "", scopes: [] as PermisoDeClave[], expires_days: 365 };

function NuevaClave({ organizationId, onCreada }: { organizationId: number; onCreada: (token: string) => void }) {
  const crear = useCrearClaveDeOrganizacion(organizationId);
  const form = useForm({ resolver: zodResolver(claveDeOrganizacion.esquema), defaultValues: VACIO });
  const errores = form.formState.errors;
  const id = React.useId();

  const enviar = form.handleSubmit((valores) =>
    crear.mutate(valores, {
      onSuccess: (nueva) => {
        form.reset(VACIO);
        onCreada(nueva.api_key);
      },
    }),
  );

  return (
    <form onSubmit={enviar} noValidate className="space-y-4">
      <div className="grid items-start gap-3 sm:grid-cols-[1fr_10rem]">
        <Field label="Nombre" htmlFor={`${id}-nombre`} error={errores.name?.message}>
          <Input id={`${id}-nombre`} placeholder="p. ej. Integración con nuestro CRM" {...form.register("name")} />
        </Field>
        <Field label="Caduca en" htmlFor={`${id}-caduca`}>
          <Controller
            control={form.control}
            name="expires_days"
            render={({ field }) => (
              <Select value={String(field.value)} onValueChange={(valor) => field.onChange(Number(valor))}>
                <SelectTrigger id={`${id}-caduca`} className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {CADUCIDADES.map(({ dias, label }) => (
                    <SelectItem key={dias} value={String(dias)}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          />
        </Field>
      </div>

      <fieldset aria-describedby={errores.scopes ? `${id}-permisos-error` : undefined}>
        <legend className={ETIQUETA_CAMPO}>Qué puede hacer</legend>
        <Controller
          control={form.control}
          name="scopes"
          render={({ field }) => (
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              {PERMISOS_OFRECIDOS.map((permiso) => (
                <label key={permiso} className="text-tf-body flex items-center gap-2">
                  <Checkbox
                    checked={field.value.includes(permiso)}
                    onCheckedChange={(marcado) =>
                      field.onChange(
                        marcado === true ? [...field.value, permiso] : field.value.filter((otro) => otro !== permiso),
                      )
                    }
                  />
                  {etiquetaPermiso(permiso)}
                </label>
              ))}
            </div>
          )}
        />
        {errores.scopes && (
          <p id={`${id}-permisos-error`} className={cn(ERROR_CAMPO, "mt-1.5")}>
            {errores.scopes.message}
          </p>
        )}
      </fieldset>

      <ErrorDeAccion error={crear.error} accion="crear la clave" />
      <Button type="submit" size="sm" disabled={crear.isPending}>
        <Plus aria-hidden="true" />
        Crear clave
      </Button>
    </form>
  );
}

function DetalleDeClave({ clave }: { clave: ClaveDeOrganizacion }) {
  const permisos = (clave.scopes ?? []).map(etiquetaPermiso).join(", ");
  return (
    <>
      <p className="text-tf-meta text-muted-foreground mt-0.5">
        {permisos && `Permisos: ${permisos}`}
        {clave.created_by_name && `${permisos ? " · " : ""}Creada por ${clave.created_by_name}`}
      </p>
      {clave.creator_left && clave.is_active && (
        <p className="mt-1.5">
          <Badge variant="warning" size="sm">
            Quien la creó ya no gestiona el equipo: rótala
          </Badge>
        </p>
      )}
    </>
  );
}

export function ClavesOrganizacionCard({ organizationId }: { organizationId: number }) {
  const { data, isPending, error, refetch } = useClavesDeOrganizacion(organizationId);
  const [reciente, setReciente] = React.useState<{ token: string; nota?: string } | null>(null);
  const claves = data?.items ?? [];

  return (
    <div className="mx-auto w-full max-w-4xl space-y-4">
      {reciente && (
        <SecretoNuevo secreto={reciente.token} onCerrar={() => setReciente(null)}>
          {reciente.nota}
        </SecretoNuevo>
      )}
      <Panel>
        <PanelTitle title="Nueva clave de API" />
        <p className="text-tf-meta text-muted-foreground mb-3">
          Para conectar los sistemas de tu empresa con Outvey. La clave es del equipo: sigue valiendo aunque quien la
          creó cambie de contraseña o se vaya, y del trabajo privado solo ve el de esta organización.
        </p>
        <NuevaClave organizationId={organizationId} onCreada={(token) => setReciente({ token })} />
      </Panel>
      <Panel>
        <PanelTitle title={data ? `Claves de API (${claves.length})` : "Claves de API"} />
        {isPending ? (
          <Skeleton className="h-20 w-full rounded-md" />
        ) : error ? (
          <PanelError
            variant="inline"
            title="No se pudieron cargar las claves de la organización"
            error={error}
            onRetry={() => void refetch()}
          />
        ) : claves.length === 0 ? (
          <PanelEmpty
            size="sm"
            title="La organización no tiene claves"
            hint="Crea una para que un CRM, un ERP o una hoja de cálculo consulte Outvey en nombre del equipo."
          />
        ) : (
          <ul className="divide-divider divide-y">
            {claves.map((clave) => (
              <ClaveFila
                key={clave.id}
                clave={clave}
                organizationId={organizationId}
                onRotada={(token, nota) => setReciente({ token, nota })}
              >
                <DetalleDeClave clave={clave} />
              </ClaveFila>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}
