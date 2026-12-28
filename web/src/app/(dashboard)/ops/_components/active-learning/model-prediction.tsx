"use client";

/**
 * Lo que el modelo cree de un expediente: la confianza binaria heredada del
 * clasificador SAP y, si el ítem trae `model`, una fila por familia con su
 * score, su umbral y el estado de la selección humana.
 */

import { Check, Circle } from "lucide-react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn, formatDate, formatPercent } from "@/lib/utils";
import type { ModelVersionInfo, QueueItem, TechModel } from "../../_lib/active-learning";

function ConfianzaBinaria({ prob }: { prob: number }) {
  return (
    <div className="flex items-center gap-2">
      <span className="text-tf-meta text-muted-foreground">Confianza SAP (sí/no):</span>
      <div className="bg-muted h-1.5 max-w-[200px] flex-1 overflow-hidden rounded-full">
        <div
          className={cn(
            "h-full rounded-full",
            prob >= 0.7 ? "bg-success" : prob >= 0.4 ? "bg-warning" : "bg-destructive",
          )}
          style={{
            width: `${Math.min(prob * 100, 100)}%`,
          }}
        />
      </div>
      <span className="tf-tnum text-tf-meta font-medium">{formatPercent(prob * 100)}</span>
    </div>
  );
}

function TechScoreRow({
  tech,
  score,
  model,
  isSelected,
  isSecondary,
  onSelect,
}: {
  tech: string;
  score: number;
  model: TechModel;
  isSelected: boolean;
  isSecondary: boolean;
  onSelect: (shiftKey: boolean) => void;
}) {
  const threshold = model.tech_thresholds[tech] ?? 0.5;
  const isPredicted = model.tech_predicted.includes(tech);
  const isPrincipal = model.tech_principal === tech;

  return (
    <button
      type="button"
      onClick={(e) => onSelect(e.shiftKey)}
      className={cn(
        "text-tf-body flex w-full items-center gap-2 rounded-md px-2 py-1 transition-colors",
        "hover:bg-muted/70 focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none",
        isSelected && "ring-primary bg-primary-hover ring-2",
        isSecondary && !isSelected && "ring-info/50 bg-info/5 ring-1",
      )}
      /* Aquí no va `Tooltip`: son ~12 filas de score por
         cada uno de los 20 items de la cola, o sea ~240
         Popovers de Radix montados de golpe. El texto
         que llevaba el `title` era además redundante con
         lo que ya se ve (barra, %, color, punto); como
         `aria-label` deja de ser sólo-ratón y encima
         expone a lectores de pantalla el estado que
         hasta ahora sólo estaba en el color. */
      aria-label={`${tech} — Score: ${formatPercent(score * 100)}, umbral ${formatPercent(threshold * 100, 0)}${
        isPrincipal ? " (principal)" : ""
      }${isSelected ? " [seleccionada]" : ""}${isSecondary ? " [secundaria]" : ""}`}
    >
      <span
        className={cn(
          // Una familia de tecnología es una palabra («SAP», «Oracle»), no un
          // código: sans, y el ancho fijo ya alinea las barras.
          "text-tf-meta w-[72px] shrink-0 truncate text-left font-medium",
          isPrincipal && "text-success",
          isSelected && "text-primary font-semibold",
          isSecondary && !isSelected && "text-info",
        )}
      >
        {tech}
      </span>
      <div className="bg-muted relative h-2 flex-1 overflow-hidden rounded-full">
        <div
          className={cn(
            "h-full rounded-full",
            isSelected
              ? "bg-primary"
              : isSecondary
                ? "bg-info"
                : score >= threshold
                  ? "bg-success"
                  : "bg-muted-foreground/30",
          )}
          style={{
            width: `${Math.min(score * 100, 100)}%`,
          }}
        />
        {threshold > 0 && threshold < 1 && (
          <div
            aria-hidden="true"
            className="bg-destructive/60 absolute inset-y-0 w-px"
            style={{ left: `${threshold * 100}%` }}
          />
        )}
      </div>
      <span className="tf-tnum text-tf-meta w-[42px] shrink-0 text-right">{formatPercent(score * 100, 0)}</span>
      {isPredicted && !isSelected && !isSecondary && (
        <Check aria-hidden="true" className="text-success h-3 w-3 shrink-0" />
      )}
      {isSelected && <Circle aria-hidden="true" className="text-primary h-2 w-2 shrink-0 fill-current" />}
      {isSecondary && !isSelected && <Circle aria-hidden="true" className="text-info h-2 w-2 shrink-0" />}
    </button>
  );
}

export function ModelPrediction({
  item,
  activeModel,
  chosenTech,
  chosenSecs,
  onSelectTech,
}: {
  item: QueueItem;
  activeModel: ModelVersionInfo | null;
  chosenTech: string | null;
  chosenSecs: Set<string>;
  onSelectTech: (tech: string, shiftKey: boolean) => void;
}) {
  // Sin puntuación del modelo, `confidence` es un relleno del contrato: se
  // trata como ausente para no pintar una confianza que nadie calculó.
  const prob = item.sin_confianza ? null : (item.confidence ?? null);
  const model = item.model;
  const sortedScores = model ? Object.entries(model.tech_scores).sort(([, a], [, b]) => b - a) : [];

  return (
    <>
      {prob != null && <ConfianzaBinaria prob={prob} />}

      {model && sortedScores.length > 0 && (
        <div>
          <div className="mb-2 flex items-center gap-2">
            <span className="text-tf-meta text-muted-foreground font-medium">Predicción del modelo</span>
            {activeModel && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <span className="text-tf-meta text-muted-foreground font-mono">(v{activeModel.version})</span>
                </TooltipTrigger>
                <TooltipContent>
                  {`Modelo v${activeModel.version}${
                    activeModel.trained_at ? ` — reentrenado ${formatDate(activeModel.trained_at)}` : ""
                  }`}
                </TooltipContent>
              </Tooltip>
            )}
          </div>
          <div className="space-y-1.5">
            {sortedScores.map(([tech, score]) => (
              <TechScoreRow
                key={tech}
                tech={tech}
                score={score}
                model={model}
                isSelected={chosenTech === tech}
                isSecondary={chosenSecs.has(tech)}
                onSelect={(shiftKey) => onSelectTech(tech, shiftKey)}
              />
            ))}
          </div>
          <p className="text-tf-micro text-muted-foreground mt-1">
            Clic: principal · Mayús + clic: secundaria · La marca vertical es el umbral del modelo
          </p>
        </div>
      )}

      {/* Con `modelo_dudoso` sí hubo puntuación, aunque no se enseñe por no estar
          validada (lo dice el aviso de la cola): negarla aquí se contradiría con
          el motivo de la tarjeta. */}
      {!model && prob == null && item.motivo !== "modelo_dudoso" && (
        <p className="text-tf-meta text-muted-foreground">Sin predicción del modelo para esta licitación.</p>
      )}
    </>
  );
}
