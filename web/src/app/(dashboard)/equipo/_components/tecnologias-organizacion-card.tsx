"use client";

/**
 * Qué vende el equipo, y por tanto qué universo puntúa el Radar por defecto.
 *
 * Hasta 2026-09 las familias del diccionario eran literales en el código: un
 * partner de Microsoft o de Salesforce heredaba el universo y el ranking
 * pensados para SAP, sin ninguna forma de decir lo contrario. Vacío sigue
 * significando «todas», que es el comportamiento anterior.
 *
 * La lista de familias válidas la manda el backend (`tecnologias_disponibles`):
 * mantenerla aquí a mano sería la lista paralela que el invariante 3 de
 * `web/AGENTS.md` prohíbe.
 *
 * Vive en Equipo › Organización, también para la organización personal: es
 * una decisión del equipo, no de cada persona, y Mi perfil solo la enseña.
 */

import { useEffect, useState } from "react";
import { toast } from "@/lib/toast";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { type OrganizacionActiva } from "@/hooks/use-organization";
import { useOrganizationSettings, useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import { nombreTecnologia } from "@/lib/tecnologias";
import { PanelAnclado } from "./panel-anclado";

export function TecnologiasOrganizacionCard({
  organizationId,
  canManage: puedeEditar,
}: {
  organizationId: OrganizacionActiva;
  canManage: boolean;
}) {
  const { data, isLoading, error, refetch } = useOrganizationSettings(organizationId);
  const update = useUpdateOrganizationSettings(organizationId);

  const [seleccion, setSeleccion] = useState<string[]>([]);
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    if (!data) return;
    setSeleccion(data.tecnologias ?? []); // eslint-disable-line react-hooks/set-state-in-effect
    setDirty(false);
  }, [data]);

  const disponibles = data?.tecnologias_disponibles ?? [];

  const alternar = (familia: string) => {
    setSeleccion((previa) => (previa.includes(familia) ? previa.filter((f) => f !== familia) : [...previa, familia]));
    setDirty(true);
  };

  return (
    <PanelAnclado id="tecnologias" title="Tecnologías de tu organización">
      <p className="text-tf-meta text-muted-foreground mb-3">
        El Radar solo puntúa licitaciones de estas familias cuando no filtras por tecnología a mano. Vacío significa
        todas.
      </p>
      <div className="space-y-3">
        {isLoading ? (
          <Skeleton className="h-10 w-full" />
        ) : error ? (
          <PanelError
            variant="inline"
            title="No se pudieron cargar las familias de tecnología"
            error={error}
            onRetry={() => void refetch()}
          />
        ) : disponibles.length === 0 ? (
          <PanelEmpty
            size="sm"
            title="Sin familias de tecnología"
            hint="El Radar puntúa todas las licitaciones mientras no haya familias entre las que elegir."
          />
        ) : (
          <div className="flex flex-wrap gap-x-4 gap-y-2">
            {disponibles.map((familia) => (
              <label key={familia} className="text-tf-body flex items-center gap-2">
                <Checkbox
                  checked={seleccion.includes(familia)}
                  disabled={!puedeEditar}
                  onCheckedChange={() => alternar(familia)}
                  aria-label={nombreTecnologia(familia)}
                />
                {nombreTecnologia(familia)}
              </label>
            ))}
          </div>
        )}

        {!puedeEditar && !isLoading && !error && (
          <p className="text-tf-meta text-muted-foreground">Solo un propietario o un administrador puede cambiarlas.</p>
        )}

        {puedeEditar && !error && disponibles.length > 0 && (
          <Button
            size="sm"
            disabled={!dirty || update.isPending}
            onClick={() =>
              update
                .mutateAsync({ tecnologias: seleccion })
                .then(() => {
                  setDirty(false);
                  toast.success("Tecnologías guardadas. El Radar ya usa este ámbito.");
                })
                // El aviso de error es el global de mutaciones (meta.errorTitle del hook, D6).
                .catch(() => undefined)
            }
          >
            Guardar tecnologías
          </Button>
        )}
      </div>
    </PanelAnclado>
  );
}
