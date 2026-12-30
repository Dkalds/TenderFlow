"use client";

import { PanelTabs } from "@/components/console/panel";
import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { EtiquetasEditorDiferido } from "@/components/etiquetas/etiquetas-diferidas";
import {
  ChipPlazo,
  PursuitLoteBadge,
  cuandoToca,
  loteEtiqueta,
  plazoVisual,
} from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { useEtiquetasDe } from "@/hooks/use-etiquetas";
import { useProximaAccion } from "@/hooks/use-pursuit-tasks";
import { esTerminal, faltaPresentar, type Pursuit } from "@/hooks/use-pursuits";
import { llevarA } from "@/lib/llevar-a";
import { cn, formatDate } from "@/lib/utils";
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

      {/* En `xl` estos datos están a la vista en la columna de la derecha. */}
      {tab === "resumen" && <EnMovil pursuit={pursuit} onCompletar={onCompletar} onEntrega={onEntrega} />}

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

/**
 * Lo que se consulta desde el móvil, sin bajar a la columna de datos: cuánto
 * queda, qué toca y los atajos que sirven en esta fase.
 */
function EnMovil({
  pursuit,
  onCompletar,
  onEntrega,
}: {
  pursuit: Pursuit;
  onCompletar: (lugar: LugarPaso) => void;
  onEntrega: () => void;
}) {
  const { texto, vence } = useProximaAccion(pursuit);
  const plazo = plazoVisual(pursuit.tender_deadline);
  const toca = plazoVisual(vence);
  const enPlazo = faltaPresentar(pursuit.status);

  return (
    <nav aria-label="Acciones rápidas de la oportunidad" className="mt-3 xl:hidden">
      <p className="text-tf-body flex flex-wrap items-center gap-x-2 gap-y-1 font-medium">
        {!enPlazo && pursuit.submitted_at ? (
          `Presentada el ${formatDate(pursuit.submitted_at)}`
        ) : !plazo ? (
          "Plazo sin confirmar"
        ) : enPlazo ? (
          <>
            <ChipPlazo plazo={plazo} />
            <span className="text-muted-foreground tf-tnum font-normal">
              {plazo.fecha}
              {plazo.hora ? " (hora peninsular)" : null}
            </span>
          </>
        ) : (
          `Plazo: ${plazo.fecha}`
        )}
      </p>
      <div className="mt-2 flex flex-wrap gap-2 empty:hidden">
        {texto ? (
          <Button
            variant="outline"
            className="h-auto min-h-11 min-w-0 flex-1 basis-56 justify-between gap-3 px-3 text-left whitespace-normal"
            onClick={() => llevarA("ficha-proxima-accion")}
          >
            <span className="min-w-0 wrap-anywhere">
              <span className="sr-only">Próxima acción: </span>
              {texto}
            </span>
            {toca ? (
              <span
                className={cn(
                  "tf-tnum text-tf-meta flex-none",
                  toca.dias <= 1 ? "text-[hsl(var(--urgency-critical))]" : "text-muted-foreground",
                )}
              >
                {cuandoToca(toca.dias)}
              </span>
            ) : null}
          </Button>
        ) : null}
        {enPlazo && pursuit.decision === "pending" ? (
          <Button className="min-h-11" variant="outline" onClick={() => onCompletar("decision")}>
            GO / NO-GO
          </Button>
        ) : null}
        {!esTerminal(pursuit.status) && pursuit.responsible_user_id == null ? (
          <Button className="min-h-11" variant="outline" onClick={() => onCompletar("responsable")}>
            Asignar responsable
          </Button>
        ) : null}
        {pursuit.status === "preparing" || pursuit.status === "submitted" ? (
          <Button className="min-h-11" variant="outline" onClick={onEntrega}>
            Entrega
          </Button>
        ) : null}
      </div>
    </nav>
  );
}
