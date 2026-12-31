"use client";

/**
 * F4.1 — probabilidad de cierre por etapa, en Equipo → Organización.
 *
 * Es el supuesto con el que el backend calcula el valor ponderado del pipeline
 * (`PursuitMetrics.pipeline_value_eur`) que Oportunidades → Rendimiento enseña. Hasta
 * ahora sólo se podía leer: todas las organizaciones ponderaban con los
 * defaults de D34.
 *
 * Qué no se hace aquí, a propósito:
 * - **Las etapas no se enumeran**: salen de `probabilidades_etapa_default`, que
 *   el backend manda con la configuración. Una etapa nueva aparece sola.
 * - **Los defaults no se copian**: un campo vacío es «el valor por defecto» y
 *   no viaja en el PUT. El placeholder enseña cuál es, leído de la respuesta.
 * - **El permiso lo decide el backend** (403 si no eres propietario ni
 *   administrador); la pantalla sólo evita ofrecer lo que va a fallar.
 */

import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { toast } from "@/lib/toast";
import { PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useOrganizationSettings, useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import type { OrganizationSettingsOut } from "@/lib/api-types";
import { probabilidadesEtapa } from "@/lib/forms/esquemas";
import { numeroDeTexto } from "@/lib/forms/valores";
import { etiquetaEtapa, ordenarEtapas } from "@/lib/pipeline-ponderado";
import { PanelAnclado } from "./panel-anclado";

interface ValoresProbabilidades {
  probabilidades_etapa: Record<string, string>;
}

/** Lo guardado como valores de formulario: vacío donde manda el default. */
function valoresDeAjustes(ajustes: OrganizationSettingsOut, etapas: readonly string[]) {
  const guardadas = ajustes.probabilidades_etapa ?? {};
  return {
    probabilidades_etapa: Object.fromEntries(
      etapas.map((etapa) => [etapa, guardadas[etapa] != null ? String(guardadas[etapa]) : ""]),
    ),
  };
}

/**
 * Las probabilidades guardadas con las etapas tocadas encima; vaciar una la
 * quita. Las demás se dejan: otro administrador puede haberlas cambiado con
 * este formulario abierto.
 */
function conEtapasTocadas(
  guardadas: Record<string, number> | undefined,
  valores: ValoresProbabilidades,
  tocadas: Partial<Record<string, boolean>>,
): Record<string, number> {
  const salida = { ...guardadas };
  for (const [etapa, texto] of Object.entries(valores.probabilidades_etapa)) {
    if (!tocadas[etapa]) continue;
    const numero = numeroDeTexto(texto);
    if (numero != null) salida[etapa] = numero;
    else delete salida[etapa];
  }
  return salida;
}

export function ProbabilidadesEtapaCard({ organizationId, canManage }: { organizationId: number; canManage: boolean }) {
  const { data, isLoading, error, refetch } = useOrganizationSettings(organizationId);

  return (
    <PanelAnclado id="probabilidades" title="Probabilidad de cierre por etapa">
      <p className="text-tf-meta text-muted-foreground mb-3">
        Con estos porcentajes se pondera el valor del Pipeline en Oportunidades › Rendimiento: cada oportunidad abierta
        cuenta su importe por la probabilidad de su etapa. Un campo vacío usa el valor por defecto.
      </p>
      {isLoading ? (
        <Skeleton className="h-40 w-full" />
      ) : error || !data ? (
        <PanelError
          variant="inline"
          title="No se pudo cargar la configuración de la organización"
          error={error ?? undefined}
          onRetry={() => void refetch()}
        />
      ) : (
        <FormularioProbabilidades
          key={JSON.stringify(data.probabilidades_etapa ?? {})}
          organizationId={organizationId}
          ajustes={data}
          canManage={canManage}
        />
      )}
    </PanelAnclado>
  );
}

function FormularioProbabilidades({
  organizationId,
  ajustes,
  canManage,
}: {
  organizationId: number;
  ajustes: OrganizationSettingsOut;
  canManage: boolean;
}) {
  const defaults = ajustes.probabilidades_etapa_default ?? {};
  const etapas = ordenarEtapas(Object.keys(defaults));
  const guardar = useUpdateOrganizationSettings(organizationId);
  const formulario = useForm<ValoresProbabilidades>({
    resolver: zodResolver(probabilidadesEtapa.esquema),
    defaultValues: valoresDeAjustes(ajustes, etapas),
  });
  const errores = formulario.formState.errors.probabilidades_etapa;
  const tocadas = formulario.formState.dirtyFields.probabilidades_etapa ?? {};

  const onSubmit = formulario.handleSubmit(async (valores) => {
    try {
      await guardar.mutateAsync((guardados) => ({
        probabilidades_etapa: conEtapasTocadas(guardados.probabilidades_etapa, valores, tocadas),
      }));
      toast.success("Probabilidades guardadas. El valor ponderado ya las usa.");
    } catch {
      // El aviso lo da el global de mutaciones, con el meta.errorTitle del hook (D6).
    }
  });

  if (etapas.length === 0) {
    return <p className="text-tf-meta text-muted-foreground">No hay etapas del Pipeline que ponderar.</p>;
  }

  return (
    <form onSubmit={onSubmit} className="space-y-3" noValidate>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {etapas.map((etapa) => {
          const id = `probabilidad-${organizationId}-${etapa}`;
          const mensaje = errores?.[etapa]?.message;
          return (
            <Field key={etapa} label={`${etiquetaEtapa(etapa)} (%)`} htmlFor={id} error={mensaje}>
              <Input
                id={id}
                inputMode="numeric"
                disabled={!canManage}
                placeholder={`${defaults[etapa]} (por defecto)`}
                {...formulario.register(`probabilidades_etapa.${etapa}`)}
              />
            </Field>
          );
        })}
      </div>
      {canManage ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" disabled={guardar.isPending || !formulario.formState.isDirty}>
            {guardar.isPending ? "Guardando…" : "Guardar probabilidades"}
          </Button>
          <span className="text-tf-meta text-muted-foreground">
            Enteros de 0 a 100. Ganadas y perdidas no se ponderan: ya no están en el Pipeline.
          </span>
        </div>
      ) : (
        <p className="text-tf-meta text-muted-foreground">Solo un propietario o un administrador puede cambiarlas.</p>
      )}
    </form>
  );
}
