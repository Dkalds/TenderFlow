"use client";

import { useState } from "react";
import { PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { useOrganizacionPersonal } from "@/hooks/use-organization";
import { nombreTecnologia } from "@/lib/tecnologias";
import { usePropuesta } from "../../mi-perfil/_hooks/use-propuesta";
import { deLaPropuesta, useImportarEmpresa } from "../_hooks/use-importar-empresa";

export function ImportarEmpresaBanda({ empresaId }: { empresaId: number }) {
  const importar = useImportarEmpresa();
  const [importado, setImportado] = useState(false);
  const esPersonal = useOrganizacionPersonal();
  const { data, error, refetch } = usePropuesta(empresaId);
  if (error)
    return (
      <PanelError
        variant="inline"
        title="No se pudo preparar el perfil de esta empresa"
        error={error}
        onRetry={() => void refetch()}
      />
    );
  if (!data) return null;
  const completa = deLaPropuesta(data);
  // La personal no declara NIF ni capacidad: guardados ahí, no se verían en ninguna pantalla.
  const propuesta = esPersonal ? { ...completa, nif: null, referencias: [] } : completa;
  const quedaFuera = esPersonal && (completa.nif !== null || completa.referencias.length > 0);
  const hayPropuesta = propuesta.nif !== null || propuesta.tecnologias.length > 0 || propuesta.referencias.length > 0;
  if (!hayPropuesta) return null;

  return (
    // Entre filetes y no en su caja: ya vive dentro del panel de la búsqueda.
    <div className="border-divider-subtle flex flex-wrap items-center justify-between gap-2 border-y py-2">
      <div className="min-w-0 space-y-0.5">
        <p className="font-medium">¿Es tu organización? Importa este perfil en un paso</p>
        <p className="text-muted-foreground">
          {[
            propuesta.nif && `NIF ${propuesta.nif}`,
            propuesta.tecnologias.length > 0 &&
              `Tecnologías: ${propuesta.tecnologias.map(nombreTecnologia).join(", ")}`,
            propuesta.referencias.length > 0 && `${propuesta.referencias.length} referencias recientes`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
        {quedaFuera && (
          <p className="text-muted-foreground">
            El NIF y las referencias se declaran en una organización compartida, no en la personal.
          </p>
        )}
      </div>
      {importado ? (
        <span role="status" className="text-success font-medium">
          {propuesta.tecnologias.length > 0 ? "Perfil guardado y alerta diaria activada" : "Perfil guardado"}
        </span>
      ) : (
        <Button
          type="button"
          size="sm"
          // El botón sólido de aquí es «Ver licitaciones», lo primero de CU-34.
          variant="outline"
          disabled={importar.isPending}
          onClick={() =>
            importar.mutate(propuesta, {
              onSuccess: () => setImportado(true),
            })
          }
        >
          {importar.isPending ? "Importando…" : "Configurar mi organización"}
        </Button>
      )}
    </div>
  );
}
