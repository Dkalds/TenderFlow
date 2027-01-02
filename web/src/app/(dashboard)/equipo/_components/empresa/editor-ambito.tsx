"use client";

/**
 * Qué concursos mira la empresa: sus tecnologías, sus comunidades y desde qué
 * importe. Es lo que puntúa el Radar por defecto y lo que levanta los edificios
 * de Empresa.
 *
 * La lista de tecnologías la manda el backend (`tecnologias_disponibles`):
 * mantenerla aquí a mano sería la lista paralela que el invariante 3 de
 * `web/AGENTS.md` prohíbe. Vacío significa «todas».
 *
 * También en la organización personal: es una decisión del equipo, no de cada
 * persona, y Mi perfil solo la enseña.
 */

import * as React from "react";
import { AvisoCambiosSinGuardar, type Guardia } from "@/components/aviso-cambios-sin-guardar";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field } from "@/components/ui/field";
import { InputImporte } from "@/components/ui/input-importe";
import { MultiSelect } from "@/components/ui/multi-select";
import { Skeleton } from "@/components/ui/skeleton";
import { ambitoEnTexto } from "@/hooks/use-ambito-equipo";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { useOrganizationSettings, useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import type { OrganizationSettingsOut } from "@/lib/api-types";
import { nombreTecnologia } from "@/lib/tecnologias";
import { toast } from "@/lib/toast";

interface Props {
  organizationId: number;
  canManage: boolean;
  onGuardado: () => void;
  guardia?: Guardia;
}

const SIN_LO_DEMAS = { cpvs: [], importe_max: null, tipos_organo: [], procedimientos_excluidos: [] };
/** Lo que también acota el Radar y aquí no tiene campo: llega al importar una empresa o por la API. */
const loDemas = ({ cpvs, importe_max, tipos_organo, procedimientos_excluidos }: OrganizationSettingsOut) => ({
  cpvs,
  importe_max,
  tipos_organo,
  procedimientos_excluidos,
});

export function EditorAmbito(props: Props) {
  const { data, error, refetch } = useOrganizationSettings(props.organizationId);
  if (error)
    return (
      <PanelError
        variant="inline"
        title="No se pudo cargar qué concursos miras"
        error={error}
        onRetry={() => void refetch()}
      />
    );
  // La `key` tira el borrador si alguien cambió el ámbito mientras tanto.
  return data ? (
    <Formulario
      key={JSON.stringify([data.tecnologias, data.ccaas, data.importe_min, loDemas(data)])}
      {...props}
      ajustes={data}
    />
  ) : (
    <Skeleton className="h-40 w-full rounded-md" />
  );
}

function Formulario({
  organizationId,
  canManage,
  onGuardado,
  guardia,
  ajustes,
}: Props & { ajustes: OrganizationSettingsOut }) {
  const guardar = useUpdateOrganizationSettings(organizationId);
  const catalogo = useMetaFilters();
  const [tecnologias, setTecnologias] = React.useState(ajustes.tecnologias ?? []);
  const [ccaas, setCcaas] = React.useState(ajustes.ccaas ?? []);
  const [importeMin, setImporteMin] = React.useState(ajustes.importe_min ?? null);
  const [quitarLoDemas, setQuitarLoDemas] = React.useState(false);
  const sucio =
    quitarLoDemas ||
    JSON.stringify([tecnologias, ccaas, importeMin]) !==
      JSON.stringify([ajustes.tecnologias ?? [], ajustes.ccaas ?? [], ajustes.importe_min ?? null]);
  const demas = ambitoEnTexto(loDemas(ajustes));
  const id = React.useId();
  const disponibles = ajustes.tecnologias_disponibles ?? [];

  const enviar = async (evento: React.FormEvent<HTMLFormElement>) => {
    evento.preventDefault();
    // Un importe que no se entiende llega como vacío: guardarlo quitaría el mínimo sin decirlo.
    const ilegible = evento.currentTarget.querySelector<HTMLElement>('[aria-invalid="true"]');
    if (ilegible) return ilegible.focus();
    try {
      await guardar.mutateAsync({
        tecnologias,
        ccaas,
        importe_min: importeMin,
        ...(quitarLoDemas && SIN_LO_DEMAS),
      });
      toast.success("Guardado. El Radar y los edificios ya usan este ámbito.");
      onGuardado();
    } catch {
      // El aviso lo da el global de mutaciones, con el meta.errorTitle del hook (D6).
    }
  };

  return (
    <form className="space-y-6" noValidate onSubmit={enviar}>
      <AvisoCambiosSinGuardar activo={sucio} guardia={guardia} />
      <fieldset className="space-y-3" disabled={!canManage}>
        <legend className="text-tf-body font-semibold">Tus tecnologías</legend>
        {disponibles.length === 0 ? (
          <PanelEmpty
            size="sm"
            title="Sin familias de tecnología"
            hint="El Radar puntúa todas las licitaciones mientras no haya familias entre las que elegir."
          />
        ) : (
          <div className="grid gap-x-4 sm:grid-cols-2">
            {disponibles.map((familia) => (
              <label key={familia} className="text-tf-body flex min-h-9 cursor-pointer items-center gap-2">
                <Checkbox
                  checked={tecnologias.includes(familia)}
                  disabled={!canManage}
                  onCheckedChange={(marcada) =>
                    setTecnologias(marcada ? [...tecnologias, familia] : tecnologias.filter((f) => f !== familia))
                  }
                  aria-label={nombreTecnologia(familia)}
                />
                {nombreTecnologia(familia)}
              </label>
            ))}
          </div>
        )}
      </fieldset>
      <Field label="Dónde" htmlFor={`${id}-ccaa`} hint="Sin ninguna elegida, en toda España.">
        <MultiSelect
          aria-label="Dónde"
          options={catalogo.data?.ccaa ?? ccaas}
          selected={ccaas}
          onChange={canManage ? setCcaas : () => undefined}
          placeholder="Toda España"
        />
      </Field>
      <Field label="Desde qué importe (€)" htmlFor={`${id}-importe`} hint="Vacío, cualquiera.">
        <InputImporte
          id={`${id}-importe`}
          valor={importeMin}
          disabled={!canManage}
          placeholder="40.000"
          onCambiar={setImporteMin}
        />
      </Field>
      {demas && (
        <div className="text-tf-body flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <p className="min-w-0">
            <span className="text-muted-foreground">También acota el Radar:</span> {demas}.
            <span role="status">{quitarLoDemas && " Se quita al guardar."}</span>
          </p>
          {canManage && (
            <Button type="button" variant="outline" size="sm" onClick={() => setQuitarLoDemas(!quitarLoDemas)}>
              {quitarLoDemas ? "Conservarlo" : "Quitarlo"}
            </Button>
          )}
        </div>
      )}
      {canManage ? (
        <Button type="submit" disabled={guardar.isPending}>
          {guardar.isPending ? "Guardando…" : "Guardar"}
        </Button>
      ) : (
        <p className="text-tf-meta text-muted-foreground">Solo un propietario o un administrador puede cambiarlo.</p>
      )}
    </form>
  );
}
