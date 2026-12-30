"use client";

import { PanelTabs } from "@/components/console/panel";
import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { EtiquetasEditorDiferido } from "@/components/etiquetas/etiquetas-diferidas";
import { PursuitLoteBadge, loteEtiqueta, plazoVisual, tonoPlazo } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { useEtiquetasDe } from "@/hooks/use-etiquetas";
import type { Pursuit } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";
import type { LugarPaso } from "../../_lib/salida-fase";
import { AccionesCabecera } from "./acciones-cabecera";
import { PathFases } from "./path-fases";
import { pestanasDeFicha, type TabKey } from "./secciones-diferidas";

/**
 * La cabecera de la ficha: qué expediente es, en qué punto del workflow está y
 * a qué parte de él se quiere ir. En móvil el título baja a su propia fila y
 * las acciones se quedan arriba, junto a la referencia.
 */
export function FichaCabecera({
  pursuit,
  objetoId,
  etiquetas,
  tab,
  onTab,
  onCompletar,
  onEntrega,
}: {
  pursuit: Pursuit;
  objetoId: string;
  etiquetas: ReturnType<typeof useEtiquetasDe>["data"];
  tab: TabKey;
  onTab: (tab: TabKey) => void;
  onCompletar: (lugar: LugarPaso) => void;
  onEntrega: () => void;
}) {
  const plazo = plazoVisual(pursuit.tender_deadline);
  return (
    <header className="border-divider bg-card flex-none border-b px-4 pt-3 md:px-6 md:pt-4">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-h-8 min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-muted-foreground text-tf-meta font-mono break-all">{pursuit.licitacion_id}</span>
          {/* El lote va aquí y no en el título: dos oportunidades del mismo
              expediente comparten título y sólo el lote las separa. */}
          {loteEtiqueta(pursuit) ? (
            <PursuitLoteBadge pursuit={pursuit} />
          ) : (
            <span className="text-muted-foreground text-tf-meta">Expediente completo</span>
          )}
          <EtiquetaChips etiquetas={etiquetas?.[objetoId]} />
          {/* El margen descuenta el relleno del botón: si baja de línea, queda a ras. */}
          <span className="-mx-2.5">
            <EtiquetasEditorDiferido
              objetoTipo="oportunidad"
              objetoId={objetoId}
              aplicadas={etiquetas?.[objetoId]}
              descripcion="esta oportunidad"
            />
          </span>
        </div>
        <AccionesCabecera pursuit={pursuit} />
      </div>

      <h1 className="font-display text-tf-title md:text-tf-display mt-1.5 max-w-[56ch] font-semibold text-balance break-words">
        {pursuit.tender_title ?? `Licitación ${pursuit.licitacion_id}`}
      </h1>
      <p className="text-tf-lede text-muted-foreground mt-1">
        {pursuit.tender_organo ?? `Referencia ${pursuit.licitacion_id}`} ·{" "}
        {pursuit.responsible_name ?? "Sin responsable"}
      </p>

      {/* En `xl` estos tres datos están a la vista en la columna de la derecha. */}
      {tab === "resumen" && (
        <nav aria-label="Acciones rápidas de la oportunidad" className="mt-3 xl:hidden">
          <p className="text-tf-body font-medium">
            {plazo?.banda === "pasado" ? "Vencido" : "Plazo"}:{" "}
            <span className={cn("tf-tnum", plazo && tonoPlazo(plazo))}>{plazo?.fecha ?? "sin confirmar"}</span>
            {plazo?.hora && <span className="text-muted-foreground"> · {plazo.hora} (hora peninsular)</span>}
          </p>
          <div className="mt-2 grid grid-cols-3 gap-2 sm:flex">
            <Button className="min-h-11" variant="outline" onClick={() => onCompletar("decision")}>
              GO / NO-GO
            </Button>
            <Button className="min-h-11" variant="outline" onClick={() => onCompletar("responsable")}>
              Responsable
            </Button>
            <Button className="min-h-11" variant="outline" onClick={onEntrega}>
              Entrega
            </Button>
          </div>
        </nav>
      )}

      <PathFases pursuit={pursuit} className="mt-4" />

      <PanelTabs
        label="Secciones de la oportunidad"
        idBase="ficha"
        value={tab}
        onChange={onTab}
        tabs={pestanasDeFicha(pursuit)}
        // El filete de abajo ya lo pone la cabecera.
        className="mt-3 border-b-0"
      />
    </header>
  );
}
