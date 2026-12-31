"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { useOrganizacionPersonal } from "@/hooks/use-organization";
import type { Schemas } from "@/lib/api-types";
import { nombreTecnologia } from "@/lib/tecnologias";
import type { EmpresaRow } from "../../competencia/_hooks/use-maestro";
import { construirPropuestaEmpresa, useImportarEmpresa } from "../_hooks/use-importar-empresa";

type Adjudicacion = Schemas["CompetitiveCompanyAwardDTO"];

export function ImportarEmpresaBanda({ empresa, historial }: { empresa: EmpresaRow; historial: Adjudicacion[] }) {
  const importar = useImportarEmpresa();
  const [importado, setImportado] = useState(false);
  const esPersonal = useOrganizacionPersonal();
  const completa = construirPropuestaEmpresa(empresa, historial);
  // La personal no declara NIF ni capacidad: guardados ahí, no se verían en ninguna pantalla.
  const propuesta = esPersonal ? { ...completa, nif: null, referencias: [] } : completa;
  const quedaFuera = esPersonal && (completa.nif !== null || completa.referencias.length > 0);
  const hayPropuesta =
    propuesta.nif !== null ||
    propuesta.tecnologias.length > 0 ||
    propuesta.cpvs.length > 0 ||
    propuesta.referencias.length > 0;
  if (!hayPropuesta) return null;

  return (
    // Entre filetes y no en su caja: ya vive dentro del panel de primeros pasos.
    <div className="border-divider-subtle flex flex-wrap items-center justify-between gap-2 border-y py-2">
      <div className="min-w-0 space-y-0.5">
        <p className="font-medium">¿Es tu organización? Importa este perfil en un paso</p>
        <p className="text-muted-foreground">
          {[
            propuesta.nif && `NIF ${propuesta.nif}`,
            propuesta.tecnologias.length > 0 &&
              `Tecnologías: ${propuesta.tecnologias.map(nombreTecnologia).join(", ")}`,
            propuesta.cpvs.length > 0 && `CPV: ${propuesta.cpvs.join(", ")}`,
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
          Perfil guardado y alerta diaria activada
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
