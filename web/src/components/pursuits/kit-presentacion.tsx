"use client";

/**
 * F2.3 — Kit de presentación: qué documentos exige el pliego, en qué sobre, y
 * cuáles están listos.
 *
 * Sin documentos extraídos el kit está vacío **y lo dice**: nunca propone una
 * lista genérica (un DEUC y una declaración responsable «por defecto» se
 * darían por leídos del pliego).
 */
import * as React from "react";
import { Loader2 } from "lucide-react";
import { toast } from "@/lib/toast";
import { Button } from "@/components/ui/button";
import { Panel, PanelEmpty, PanelError, PanelLoading, SUPERFICIE_PANEL } from "@/components/console/panel";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { KitFila } from "@/components/pursuits/kit-fila";
import { KitSobre } from "@/components/pursuits/kit-sobre";
import { useOrganizationMembers } from "@/hooks/use-organization";
import { useTenderFactSheetExtraction } from "@/hooks/use-tender-fact-sheet";
import type { EvidenceRef } from "@/lib/api-types";
import { cn } from "@/lib/utils";
import {
  type ItemKit,
  type KitPresentacion,
  registrarKitAbierto,
  resumenKit,
  usePursuitKit,
} from "@/hooks/use-pursuit-kit";

/** Lo que va en cada uno es como los reparte la lectura del pliego, no el número que él les ponga. */
const SOBRES: Array<{ key: ItemKit["sobre"]; letra?: string; titulo: string }> = [
  { key: "sobre_a", letra: "A", titulo: "Administrativa" },
  { key: "sobre_b", letra: "B", titulo: "Técnica" },
  { key: "sobre_c", letra: "C", titulo: "Económica" },
  { key: "otro", titulo: "Otros documentos" },
];

const ANCLA = { id: "ficha-kit", tabIndex: -1, "aria-label": "Kit de presentación" } as const;

export function KitPresentacionPanel({ pursuitId, organizationId }: { pursuitId: number; organizationId: number }) {
  const { data: kit, isPending, error, refetch } = usePursuitKit(pursuitId);
  const miembros = useOrganizationMembers(organizationId).data ?? [];
  const [cita, setCita] = React.useState<EvidenceRef | null>(null);

  const registrado = React.useRef(false);
  React.useEffect(() => {
    if (kit && !registrado.current) {
      registrado.current = true;
      registrarKitAbierto(kit);
    }
  }, [kit]);

  if (isPending) {
    return (
      <Panel {...ANCLA} role="region">
        <PanelLoading height={160} />
      </Panel>
    );
  }
  if (error || !kit) {
    return (
      <Panel {...ANCLA} role="region">
        <PanelError
          variant="inline"
          title="No se pudo cargar el kit de presentación"
          error={error}
          message={error ? undefined : "No hay respuesta que enseñar. Vuelve a intentarlo."}
          onRetry={() => void refetch()}
        />
      </Panel>
    );
  }
  if (kit.sin_extraccion || !kit.items?.length) {
    return (
      <Panel {...ANCLA} role="region" className="outline-none">
        <KitSinDocumentos licitacionId={kit.licitacion_id} estadoFicha={kit.estado_ficha} />
      </Panel>
    );
  }

  return (
    // El destino del paso «Documentación del kit lista».
    <section {...ANCLA} className={cn(SUPERFICIE_PANEL, "min-w-0 outline-none")}>
      {SOBRES.map(({ key, letra, titulo }) => {
        const items = (kit.items ?? []).filter((item) => item.sobre === key);
        return items.length === 0 ? null : (
          <KitSobre key={key} letra={letra} titulo={titulo} {...resumenKit({ ...kit, items })}>
            {items.map((item) => (
              <KitFila
                key={item.clave}
                item={item}
                pursuitId={pursuitId}
                organizationId={organizationId}
                licitacionId={kit.licitacion_id}
                miembros={miembros}
                verCita={setCita}
              />
            ))}
          </KitSobre>
        );
      })}
      <PaginaPliegoDialog licitacionId={kit.licitacion_id} cita={cita} onClose={() => setCita(null)} />
    </section>
  );
}

/**
 * Un kit vacío dice por qué. Sin ficha (o con la última extracción fallida) se
 * puede lanzar desde aquí, y el kit se rellena solo al terminar
 * (`useTenderFactSheetExtraction` invalida el kit). Con ficha y sin documentos
 * no hay botón: volver a extraer el mismo pliego no los hace aparecer.
 *
 * Componente aparte para que el sondeo del estado de la extracción solo exista
 * cuando el kit está vacío.
 */
function KitSinDocumentos({
  licitacionId,
  estadoFicha,
}: {
  licitacionId: string;
  estadoFicha: KitPresentacion["estado_ficha"];
}) {
  const extraction = useTenderFactSheetExtraction(licitacionId);
  const extrayendo = extraction.isStarting || extraction.running;

  if (estadoFicha === "extraida") {
    return (
      <PanelEmpty
        size="linea"
        title="La ficha del pliego no recoge documentos exigidos"
        hint="Aquí no se propone una lista genérica: revisa el pliego en «Encaje» antes de dar la oferta por completa."
      />
    );
  }

  const lanzar = async () => {
    try {
      await extraction.start();
      toast.info("Extracción lanzada: el kit se rellenará al terminar");
    } catch {
      // El aviso lo da el global de mutaciones, con el meta.errorTitle del hook.
    }
  };

  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
      <PanelEmpty
        size="linea"
        className="min-w-0 flex-1 basis-72"
        title={
          extrayendo
            ? "Extrayendo la ficha del pliego…"
            : estadoFicha === "fallida"
              ? "La última extracción de la ficha falló"
              : "Aún no hay ficha del pliego"
        }
        hint={
          extrayendo
            ? "Puedes seguir trabajando: el kit aparecerá aquí al terminar."
            : estadoFicha === "fallida"
              ? "El motivo está en «Encaje». Puedes volver a intentarlo."
              : "Los documentos del kit salen de la ficha del pliego. Extráela para ver qué pide y en qué sobre."
        }
      />
      {/* `outline`: el botón macizo de la ficha es el que mueve la fase. */}
      <Button variant="outline" size="sm" onClick={() => void lanzar()} disabled={extrayendo}>
        {extrayendo ? (
          <>
            <Loader2 className="animate-spin" aria-hidden="true" />
            Extrayendo…
          </>
        ) : estadoFicha === "fallida" ? (
          "Reintentar"
        ) : (
          "Extraer ficha"
        )}
      </Button>
    </div>
  );
}
