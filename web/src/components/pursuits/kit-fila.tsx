"use client";

import { BotonCita } from "@/components/pliego/tarifas-presupuesto";
import { KitDocumento } from "@/components/pursuits/kit-documento";
import { KitReparto } from "@/components/pursuits/kit-reparto";
import { SugerenciaBiblioteca } from "@/components/pursuits/sugerencia-biblioteca";
import { Checkbox } from "@/components/ui/checkbox";
import { usePuedeEscribir, type OrganizationMember } from "@/hooks/use-organization";
import { useMarcarKitItem, type ItemKit } from "@/hooks/use-pursuit-kit";
import type { EvidenceRef } from "@/lib/api-types";
import { cn } from "@/lib/utils";

const ESTADO_TAREA: Record<string, string> = {
  en_curso: "Tarea en curso",
  hecha: "Su tarea está hecha: falta marcarlo",
  descartada: "Su tarea se descartó",
};

/** La casilla de un documento: a donde lleva su hoja en el río. */
export const idDeDocumento = (pursuitId: number, clave: string) => `kit-${pursuitId}-${clave}`;

/** Un documento que pide el pliego: si está, dónde lo pide, quién lo lleva y con qué se prepara. */
export function KitFila({
  item,
  pursuitId,
  organizationId,
  licitacionId,
  miembros,
  verCita,
}: {
  item: ItemKit;
  pursuitId: number;
  organizationId: number;
  licitacionId: string;
  miembros: readonly OrganizationMember[];
  verCita: (cita: EvidenceRef) => void;
}) {
  const marcar = useMarcarKitItem(pursuitId);
  const editable = usePuedeEscribir();
  const id = idDeDocumento(pursuitId, item.clave);
  const matices = [
    item.subsanable === true && "Subsanable",
    item.revisar && "Revisar: confirma el requisito actual",
    !item.listo && item.tarea_estado && ESTADO_TAREA[item.tarea_estado],
  ].filter(Boolean);
  return (
    <li className="flex items-start gap-3 px-4 py-3 md:px-5">
      <Checkbox
        id={id}
        className="diana-tactil mt-0.5 size-5 scroll-mt-4"
        checked={item.listo}
        disabled={!editable || marcar.isPending}
        onCheckedChange={(listo) => marcar.mutate({ clave: item.clave, listo, huella: item.huella })}
      />
      <div className="flex min-w-0 flex-1 flex-wrap items-start gap-x-4 gap-y-1">
        <div className="min-w-0 flex-1 basis-56">
          <label
            htmlFor={id}
            className={cn("text-tf-body block py-0.5 font-medium wrap-anywhere", item.listo && "text-muted-foreground")}
          >
            {item.nombre}
          </label>
          {/* La lectura del pliego a veces repite ahí el nombre. */}
          {item.descripcion && item.descripcion !== item.nombre ? (
            <p className="text-tf-meta text-muted-foreground max-w-prose">{item.descripcion}</p>
          ) : null}
          {matices.length > 0 ? (
            <p className={cn("text-tf-meta", item.revisar ? "text-destructive" : "text-muted-foreground")}>
              {matices.join(" · ")}
            </p>
          ) : null}
          {item.listo ? null : (
            <SugerenciaBiblioteca pursuitId={pursuitId} organizationId={organizationId} pedido={item.nombre} />
          )}
          {item.plantilla ? (
            <KitDocumento
              pursuitId={pursuitId}
              licitacionId={licitacionId}
              plantilla={item.plantilla}
              nombre={item.nombre}
            />
          ) : null}
        </div>
        <div className="text-tf-meta flex flex-none items-center gap-3 max-sm:w-full max-sm:justify-between">
          {item.origen?.length ? <BotonCita evidencia={item.origen} onVer={verCita} que={item.nombre} /> : <span />}
          <KitReparto item={item} pursuitId={pursuitId} miembros={miembros} editable={editable} />
        </div>
      </div>
    </li>
  );
}
