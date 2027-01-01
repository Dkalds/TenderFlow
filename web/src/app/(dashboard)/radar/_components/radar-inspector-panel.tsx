"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { PanelEmpty } from "@/components/console/panel";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import type { AccionAplazar, RadarTender } from "@/hooks/use-radar";
import type { ModoInspector } from "../_hooks/use-media-query";
import { filaActiva } from "../_hooks/use-radar-teclado";
import type { Descarte } from "./radar-descarte-motivo";

const RadarInspector = dynamic(() => import("./radar-inspector").then((m) => m.RadarInspector), {
  loading: () => (
    <p className="text-muted-foreground p-4" role="status">
      Cargando ficha…
    </p>
  ),
});

/**
 * Dónde vive el inspector, según el ancho.
 *
 * - **≥ xl — anclado.** Sus 432 px conviven con la lista, y el panel sigue a la
 *   selección: recorrer con J/K es leer el detalle de cada fila sin ningún
 *   gesto extra.
 * - **md–xl — `Sheet`.** No caben dos superficies a la vez, pero sí una encima.
 *   No se abre solo al seleccionar —eso convertiría cada J/K en un panel que
 *   tapa la lista—: se abre con «Ver ficha», el disparador que las acciones de
 *   la fila añaden justo en esta franja.
 * - **< md — nada.** Lo accionable ya baja entero a la ficha (seguir, descartar
 *   y abrir). Para leer el expediente, «Ver ficha» abre la ficha flotante.
 */
export function RadarInspectorPanel({
  modo,
  tender,
  opening,
  abierta,
  onAbiertaChange,
  onFollowed,
  onDismiss,
  onAplazar,
  onOpenPursuit,
  descarte,
}: {
  descarte: Descarte;
  modo: ModoInspector;
  tender: RadarTender | undefined;
  opening: boolean;
  abierta: boolean;
  onAbiertaChange: (abierta: boolean) => void;
  /** Tras alternar «Seguir», con el estado nuevo. */
  onFollowed: (ahoraSigue: boolean) => void;
  onDismiss: () => void;
  onAplazar: (accion: AccionAplazar, dias: number) => void;
  onOpenPursuit: () => void;
}) {
  // Ensanchar la ventana hasta `xl` ancla el inspector: dejar el Sheet marcado
  // como abierto haría que volver a estrecharla lo resucitara sin que nadie lo
  // pidiera.
  React.useEffect(() => {
    if (modo !== "sheet" && abierta) onAbiertaChange(false);
  }, [modo, abierta, onAbiertaChange]);

  // `hidden` solo oculta: montar aquí en móvil también descargaría el inspector
  // y consultaría la competencia esperada aunque no se abra ninguna ficha.
  const contenido = tender && (
    <RadarInspector
      key={tender.id_externo}
      tender={tender}
      onFollowed={onFollowed}
      onDismiss={onDismiss}
      onAplazar={onAplazar}
      onOpenPursuit={onOpenPursuit}
      descarte={descarte}
      opening={opening}
      onClose={modo === "sheet" ? () => onAbiertaChange(false) : undefined}
    />
  );

  return (
    <>
      <aside className="bg-card hidden w-[432px] flex-none flex-col xl:flex">
        {modo === "anclado" &&
          (contenido ?? (
            <PanelEmpty
              className="flex-1 px-8"
              title="Ninguna señal seleccionada"
              hint="Selecciona una señal para ver su desglose de score, sus fechas y quién suele ganar en ese órgano."
            />
          ))}
      </aside>

      <Sheet open={modo === "sheet" && abierta && tender != null} onOpenChange={onAbiertaChange}>
        <SheetContent
          side="right"
          data-slot="radar-inspector"
          // Descartar desde aquí se lleva la fila que la abrió y deja la siguiente.
          sinOrigen={filaActiva}
          // `p-0` porque el inspector trae su propio ritmo de márgenes, y
          // `[&>button]:hidden` esconde la X que el Sheet pone en `right-4
          // top-4`: ahí ya está el score de la señal, y el inspector tiene su
          // propio cierre rotulado en español.
          className="flex w-[min(28rem,92vw)] flex-col gap-0 p-0 sm:max-w-none [&>button]:hidden"
          aria-describedby={undefined}
        >
          <SheetTitle className="sr-only">Ficha de la señal</SheetTitle>
          {contenido}
        </SheetContent>
      </Sheet>
    </>
  );
}
