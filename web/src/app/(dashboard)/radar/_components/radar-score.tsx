"use client";

import { CotaScore } from "@/components/console/chip-banda";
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
  compacta,
  sinInspector,
  descarte,
  onExplicacion,
  afinidadOrigen,
}: {
  tender: RadarTender;
  /** Fila de 44 px: la cota baja una talla. */
  compacta: boolean;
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
              ? // Empieza por lo que se ve: es lo que dice quien maneja la página por voz.
                `${[Math.round(tender.score), tender.band].filter((x) => x != null && x !== "").join(" ")}: ver de qué está hecha la puntuación`
              : "Sin puntuar: este expediente no tiene puntuación"
          }
          className="focus-visible:ring-ring relative z-10 flex w-14 flex-none cursor-pointer flex-col items-center gap-1 self-start rounded-md focus-visible:ring-2 focus-visible:outline-none lg:w-full lg:flex-row lg:gap-2 lg:self-center"
        >
          <CotaScore score={tender.score} banda={tender.band} size={compacta ? "sm" : "md"} />{" "}
          {/* La huella es de la tabla: en la ficha de móvil el sitio es del título. */}
          <span className="flex min-w-0 flex-col items-start gap-1">
            <HuellaScore
              desglose={tender.desglose}
              pesos={tender.pesos}
              className={cn("hidden lg:block", claseTextoBanda(tender.band))}
            />
            {/* Con score y sin banda no se inventa una: sin score, se dice. */}
            <span className="text-tf-micro text-muted-foreground text-center leading-none font-medium lg:text-left">
              {tender.score == null ? "Sin puntuar" : tender.band || null}
            </span>
          </span>
        </button>
      </PopoverTrigger>
      <PopoverContent
        aria-label="Puntuación"
        align="start"
        className="w-[min(22rem,92vw)] p-4"
        onClick={(e) => e.stopPropagation()}
      >
        {sinInspector && (
          <div className="border-divider mb-3 border-b pb-2">
            <RadarDecision tender={tender} />
            <DescarteConMotivoPlegado tender={tender} descarte={descarte} />
          </div>
        )}
        <p className="text-tf-body mb-3 font-semibold">Cómo se compone esta puntuación</p>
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
