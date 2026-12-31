"use client";

/**
 * F6.3 — «Exportar a CRM»: el tablero en el CSV del mapeo genérico (D35).
 *
 * `GET /api/v1/exports/crm` devuelve una fila por oportunidad con las columnas
 * de `docs/integraciones/crm.md` (cuenta = órgano, etapa traducida al embudo
 * estándar), listas para el asistente de importación de Salesforce o Dynamics.
 * Va por `triggerDownload`, que mira el estado antes de prometer un fichero y
 * emite `export_lanzado` con `formato=crm` tras el 200.
 */

import * as React from "react";
import { Download, Loader2 } from "lucide-react";
import { organizacionResuelta, useActiveOrganizationId, type OrganizacionActiva } from "@/hooks/use-organization";
import { Button } from "@/components/ui/button";
import { Pista } from "@/components/ui/pista";
import { toast } from "@/lib/toast";

export function urlExportCrm(organizationId: OrganizacionActiva): string {
  const query = new URLSearchParams();
  if (organizationId != null) query.set("organization_id", String(organizationId));
  const qs = query.toString();
  return `/api/v1/exports/crm${qs ? `?${qs}` : ""}`;
}

export function ExportarCrm() {
  const organizationId = useActiveOrganizationId();
  const [descargando, setDescargando] = React.useState(false);

  const exportar = async () => {
    setDescargando(true);
    try {
      // El código de descarga, al pulsar: no hace falta para pintar el tablero.
      const { triggerDownload } = await import("@/lib/export");
      await triggerDownload(urlExportCrm(organizationId));
    } catch {
      toast.error("No se pudo descargar el fichero", { description: "Recarga la página y repítelo." });
    } finally {
      setDescargando(false);
    }
  };

  return (
    <Pista contenido="Exportar a CRM">
      <Button
        type="button"
        variant="outline"
        size="icon-sm"
        className="diana-tactil flex-none"
        aria-label={descargando ? "Exportando…" : "Exportar a CRM"}
        onClick={() => void exportar()}
        // Hasta que no se sabe la organización, el botón no exporta: aquí el
        // ámbito equivocado no es un parpadeo que se corrige solo, es un CSV que
        // el usuario se lleva a su CRM. Son milisegundos al cargar la pantalla.
        disabled={descargando || !organizacionResuelta(organizationId)}
      >
        {descargando ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Download aria-hidden="true" />}
      </Button>
    </Pista>
  );
}
