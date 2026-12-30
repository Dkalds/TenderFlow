"use client";

import { HuellaScore } from "@/components/huella-score";
import { ScoreDesglose } from "@/components/score-desglose";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { RadarTender } from "@/hooks/use-radar";
import { cn } from "@/lib/utils";
import { RadarDecision } from "./radar-decision";
import { DescarteConMotivoPlegado, type Descarte } from "./radar-descarte-motivo";
import { claseTextoBanda } from "./radar-shared";

/**
 * La puntuación de una fila, que abre su propio desglose. Es un `Popover` y no
 * un `title` nativo por dos razones: el `title` no se dispara con teclado y aquí
 * el contenido no es una etiqueta sino datos. El `stopPropagation` evita que
 * abrir la explicación cuente como seleccionar la fila.
 */
export function RadarScore({
  tender,
  sinInspector,
  descarte,
  onExplicacion,
  afinidadOrigen,
}: {
  tender: RadarTender;
  /** En móvil no hay inspector: el siguiente paso y el descarte con motivo van aquí. */
  sinInspector: boolean;
  descarte: Descarte;
  /** F1.3 — se abrió «cómo se compone esta puntuación» de esta fila. */
  onExplicacion?: (tender: RadarTender) => void;
  afinidadOrigen?: string | null;
}) {
  return (
    <Popover onOpenChange={(abierto) => abierto && onExplicacion?.(tender)}>
      <PopoverTrigger asChild>
        <button
          type="button"
          data-slot="radar-score"
          onClick={(e) => e.stopPropagation()}
          aria-label={
            tender.score != null
              ? `Ver de qué está hecha la puntuación ${Math.round(tender.score)}`
              : "Este expediente no está puntuado"
          }
          className="focus-visible:ring-ring relative z-10 flex flex-none cursor-pointer flex-col items-start gap-0.5 rounded-sm focus-visible:ring-2 focus-visible:outline-none"
        >
          {/* Cifra y huella en la misma línea: caben en los 52 px de la
              columna, así que la rejilla no cambia. */}
          <span
            className={cn(
              "tf-tnum text-tf-lede flex items-center gap-1 leading-none font-semibold",
              claseTextoBanda(tender.band),
            )}
          >
            {tender.score != null ? Math.round(tender.score) : "—"}
            <HuellaScore desglose={tender.desglose} pesos={tender.pesos} className="flex-none" />
          </span>
          {/* La banda en frase y a 11 px, como el chip del inspector. Fue
              «s/p» y luego un rótulo en versal de 8 px: un código que nadie
              fuera del equipo podía leer. Con score y sin banda no se
              inventa una: sin score, se dice. */}
          <span className="text-tf-micro text-muted-foreground leading-none font-medium">
            {tender.score == null ? "Sin puntuar" : tender.band || null}
          </span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[300px]" onClick={(e) => e.stopPropagation()}>
        {sinInspector && (
          <div className="border-divider mb-3 border-b pb-2">
            <RadarDecision tender={tender} />
            <DescarteConMotivoPlegado tender={tender} descarte={descarte} />
          </div>
        )}
        <p className="text-tf-meta mb-2.5 font-semibold">Cómo se compone esta puntuación</p>
        <ScoreDesglose
          desglose={tender.desglose}
          pesos={tender.pesos}
          riesgos={tender.risk_flags}
          explicacion={tender.explicacion}
          afinidadOrigen={afinidadOrigen}
        />
        <p className="text-tf-micro text-muted-foreground mt-2.5">
          Ordena las licitaciones abiertas del Radar. No es una recomendación comercial ni una probabilidad de ganar.
        </p>
      </PopoverContent>
    </Popover>
  );
}
