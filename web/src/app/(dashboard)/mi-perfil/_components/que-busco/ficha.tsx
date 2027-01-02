"use client";

/** Por qué una licitación es para ti, o qué cambiar para que lo sea. */

import { useEffect, useRef } from "react";
import { X } from "lucide-react";
import { CotaScore } from "@/components/console/chip-banda";
import { BarraPct } from "@/components/console/dibujos";
import { PanelError } from "@/components/console/panel";
import { SUPERFICIE_PANEL } from "@/components/console/superficie";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { filasDesglose } from "@/lib/desglose-score";
import { cn } from "@/lib/utils";
import { useEncaje } from "../../_hooks/use-encaje";
import { xDeImporte } from "../../_lib/mar";
import { importeYPlazo, rotuloDeArreglo, veredicto, type Arreglo, type Encaje } from "../../_lib/textos";

export function Ficha({
  licitacionId,
  importe,
  cuerpo,
  onArreglar,
  onCerrar,
}: {
  licitacionId: string;
  /** El de su punto, si está en el mar: decide el lado antes de que llegue la ficha. */
  importe: number | null;
  cuerpo: string | null;
  onArreglar: (arreglo: Arreglo) => void;
  onCerrar: () => void;
}) {
  const { data, error, refetch } = useEncaje(cuerpo, licitacionId);
  const caja = useRef<HTMLDivElement>(null);

  // Se abre desde un punto, un resultado o la lista: el foco va a lo que se ha pedido ver.
  useEffect(() => caja.current?.focus({ preventScroll: true }), [licitacionId]);
  useEffect(() => {
    const ficha = caja.current;
    const alEscape = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCerrar();
    };
    ficha?.addEventListener("keydown", alEscape);
    return () => ficha?.removeEventListener("keydown", alEscape);
  }, [onCerrar]);

  return (
    <div
      ref={caja}
      role="dialog"
      tabIndex={-1}
      aria-label="Por qué es para ti o no"
      className={cn(
        SUPERFICIE_PANEL,
        "anim-duration-200 animate-in fade-in-0 relative p-4 shadow-md outline-none md:absolute md:bottom-2.5 md:z-10 md:w-108",
        // Al lado contrario del punto, para no taparlo.
        xDeImporte(importe) > 560 ? "md:left-7" : "md:right-7",
      )}
    >
      <Button
        variant="ghost"
        size="icon-sm"
        aria-label="Cerrar"
        onClick={onCerrar}
        className="absolute top-2.5 right-2.5"
      >
        <X aria-hidden="true" />
      </Button>
      {data ? (
        <Detalle encaje={data} onArreglar={onArreglar} />
      ) : error ? (
        <PanelError
          variant="inline"
          title="No se pudo ver esta licitación"
          error={error}
          onRetry={() => void refetch()}
          className="pr-8"
        />
      ) : (
        <div aria-busy="true" className="space-y-3">
          <Skeleton className="h-11 w-5/6 rounded-md" />
          <Skeleton className="h-10 w-full rounded-md" />
          <Skeleton className="h-14 w-full rounded-md" />
        </div>
      )}
    </div>
  );
}

function Detalle({ encaje, onArreglar }: { encaje: Encaje; onArreglar: (arreglo: Arreglo) => void }) {
  const { arreglo } = encaje;
  const paraTi = encaje.encaje === "para_ti" && !encaje.fuera;
  return (
    <>
      <div className="flex items-start gap-3 pr-8">
        <CotaScore score={encaje.score} banda={encaje.band} size="md" />
        <div className="min-w-0">
          <p className="text-tf-body font-semibold">{encaje.organo_contratacion ?? "Órgano sin publicar"}</p>
          <p className="text-tf-meta text-muted-foreground mt-0.5 line-clamp-2">
            <TituloLicitacion titulo={encaje.titulo ?? encaje.id_externo} />
          </p>
          <p className="text-tf-meta tf-tnum mt-1">{importeYPlazo(encaje.importe, encaje.fecha_limite)}</p>
        </div>
      </div>
      <div
        className={cn(
          "mt-3 flex items-center gap-3 rounded-md px-3 py-2",
          paraTi ? "bg-primary-selected text-primary" : "bg-warning/10",
        )}
      >
        <p role="status" className="text-tf-body flex-1 font-medium text-pretty">
          {veredicto(encaje)}
        </p>
        {arreglo && !encaje.fuera && (
          <Button size="sm" className="flex-none" onClick={() => onArreglar(arreglo)}>
            {rotuloDeArreglo(arreglo)}
          </Button>
        )}
      </div>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 md:grid-cols-3">
        {filasDesglose(encaje.desglose, encaje.pesos)
          .filter(({ dimension }) => dimension !== "riesgo")
          .map(({ dimension, nombre, puntos, parte, maximo }) => (
            <div key={dimension} className="text-tf-micro">
              <div className="flex justify-between gap-1">
                <dt className="truncate">{nombre}</dt>
                <dd className="text-muted-foreground tf-tnum">
                  {Math.round(puntos)}
                  <span className="sr-only"> de {maximo ?? 0}</span>
                </dd>
              </div>
              <BarraPct pct={maximo ? parte * 100 : 0} className="mt-1" />
            </div>
          ))}
      </dl>
    </>
  );
}
