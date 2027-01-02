"use client";

/**
 * Las acciones de la ficha que llevan a decidir: abrir (o ver) la oportunidad
 * del expediente, extraer lo que dice su pliego y descargar su dossier de
 * decisión.
 *
 * «Abrir oportunidad» usa la misma mutación que el Radar. El alta es
 * idempotente por organización y expediente, así que repetirla devuelve la que
 * ya existe; aun así, si ya hay una, el botón lleva a ella en vez de ofrecer
 * crearla (`GET /pursuits?licitacion_id=`).
 */

import * as React from "react";
import Link from "next/link";
import { Loader2 } from "lucide-react";
import { toast } from "@/lib/toast";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useAbrirOportunidad } from "@/hooks/use-abrir-oportunidad";
import { useActiveOrganizationId, useRolActivo } from "@/hooks/use-organization";
import { usePursuits } from "@/hooks/use-pursuits";
import { useTenderFactSheet, useTenderFactSheetExtraction } from "@/hooks/use-tender-fact-sheet";
import { triggerDownload } from "@/lib/export";
import { ICONO_CONCEPTO, ICONO_ENTIDAD } from "@/lib/iconos";

const IconoOportunidad = ICONO_ENTIDAD.oportunidad;
const IconoExportar = ICONO_CONCEPTO.exportar;
const IconoPliego = ICONO_CONCEPTO.investigar;

export function OportunidadBoton({ licitacionId }: { licitacionId: string }) {
  const existentes = usePursuits({ licitacion_id: licitacionId, limit: 1 });
  const { abrir, abriendo } = useAbrirOportunidad(licitacionId);
  const soloLee = useRolActivo() === "viewer";
  const existente = existentes.data?.items?.[0];

  if (existente) {
    return (
      <Button asChild variant="outline" size="sm">
        <Link href={`/oportunidades/${existente.id}`}>
          <IconoOportunidad aria-hidden="true" />
          Ver oportunidad
        </Link>
      </Button>
    );
  }
  if (soloLee) return null;

  return (
    <Button
      type="button"
      size="sm"
      onClick={() => void abrir()}
      // Mientras no se sabe si ya hay una, crearla podría duplicar la intención.
      disabled={existentes.isPending || abriendo}
      aria-busy={abriendo}
    >
      <IconoOportunidad aria-hidden="true" />
      {abriendo ? "Abriendo…" : "Abrir oportunidad"}
    </Button>
  );
}

/**
 * La extracción del pliego, lanzada desde donde haga falta: la cabecera,
 * Requisitos o el guion. Comparten consultas, así que lanzarla en un sitio la
 * pone en «Extrayendo…» en los demás. `disponible` es que falta por extraer;
 * repetir la de un pliego ya leído solo se ofrece en Requisitos.
 */
export function useExtraerPliego(licitacionId: string) {
  const ficha = useTenderFactSheet(licitacionId);
  const extraccion = useTenderFactSheetExtraction(licitacionId);
  const extrayendo = extraccion.isStarting || extraccion.running;
  const record = ficha.data;
  const yaExtraida =
    record != null && record.facts != null && (record.status === "extracted" || record.status === "needs_review");

  const extraer = async () => {
    try {
      await extraccion.start();
      toast.info("Extracción lanzada: lo que pide el pliego aparecerá en Requisitos en unos minutos");
    } catch {
      // El aviso lo da el global de mutaciones, con el meta.errorTitle del hook (D6).
    }
  };

  return {
    extrayendo,
    etapa: extraccion.etapaDetalle,
    disponible: !extrayendo && !ficha.isLoading && !yaExtraida,
    extraer,
  };
}

export function ExtraerPliegoBoton({ licitacionId }: { licitacionId: string }) {
  const { extrayendo, disponible, extraer } = useExtraerPliego(licitacionId);
  if (!extrayendo && !disponible) return null;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => void extraer()}
          disabled={extrayendo}
          aria-busy={extrayendo}
        >
          {extrayendo ? <Loader2 className="animate-spin" aria-hidden="true" /> : <IconoPliego aria-hidden="true" />}
          {extrayendo ? "Extrayendo pliego…" : "Extraer pliego"}
        </Button>
      </TooltipTrigger>
      <TooltipContent>Lotes, criterios, solvencia y ANS, con la página del pliego que los cita</TooltipContent>
    </Tooltip>
  );
}

export function useDossier(licitacionId: string) {
  const organizationId = useActiveOrganizationId();
  // El PDF se compone al pedirlo y tarda: sin estado, un segundo clic lo bajaba dos veces.
  const [generando, setGenerando] = React.useState(false);
  const url = `/api/v1/licitaciones/${encodeURIComponent(licitacionId)}/dossier.pdf${
    organizationId != null ? `?organization_id=${organizationId}` : ""
  }`;
  const descargar = async () => {
    setGenerando(true);
    try {
      await triggerDownload(url);
    } finally {
      setGenerando(false);
    }
  };
  return { generando, descargar };
}

export function DossierBoton({ licitacionId }: { licitacionId: string }) {
  const { generando, descargar } = useDossier(licitacionId);
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      onClick={() => void descargar()}
      disabled={generando}
      aria-busy={generando}
    >
      <IconoExportar aria-hidden="true" />
      {generando ? "Generando dossier…" : "Dossier PDF"}
    </Button>
  );
}
