"use client";

/**
 * Decidir el GO/NO-GO **desde donde se está mirando** la oportunidad.
 *
 * La decisión solo se podía tomar en la ficha y solo en la fase «Decisión»:
 * llegar hasta ahí desde «Identificada» eran dos cambios de fase previos, y un
 * equipo pequeño no los daba —las oportunidades se quedaban sin decidir hasta
 * que el plazo pasaba—. Aquí la decisión cuesta una elección y un motivo, y
 * lleva la oportunidad a donde la propia decisión manda: el GO a «Preparando
 * oferta» (la API deja saltar las fases previas cuando hay GO) y el NO-GO a
 * retirada.
 *
 * El motivo no es opcional: la API rechaza una decisión sin él, y es lo único
 * que explica en el historial por qué se fue o no se fue a una licitación. En
 * un NO-GO se marca la causa, que se cuenta en Resultados y hace de texto; solo
 * «Otro», que no explica nada, lo pide escrito.
 *
 * El NO-GO no tiene deshacer —`withdrawn` es terminal— y por eso se avisa en la
 * propia capa, antes de guardar: elegirlo, escribir el motivo y pulsar ya son
 * tres gestos deliberados, y un diálogo de confirmación encima sería el cuarto.
 */

import * as React from "react";
import { Button, type ButtonProps } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Textarea } from "@/components/ui/textarea";
import { decisionLabel, statusLabel } from "@/components/pursuits/pursuit-presenters";
import { type CausaRetirada, SelectorCausa, cambioDeRetirada } from "@/components/pursuits/selector-causa";
import { MOTIVOS_RETIRADA } from "@/lib/motivos-perdida";
import type { UpdatePursuitInput } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";

export type DecisionTomada = "go" | "no_go";

export type Decision =
  { decision: "go"; motivo: string } | { decision: "no_go"; motivo: string; codigo: CausaRetirada };

const OPCIONES: readonly DecisionTomada[] = ["go", "no_go"];

/**
 * El PATCH que registra la decisión **y** mueve la oportunidad con ella, en un
 * solo cambio.
 */
export function cambioDeDecision(tomada: Decision, expectedVersion: number): UpdatePursuitInput {
  if (tomada.decision === "go") {
    return {
      status: "preparing",
      decision: "go",
      decision_reason: tomada.motivo,
      expected_version: expectedVersion,
    };
  }
  return {
    ...cambioDeRetirada({ codigo: tomada.codigo, nota: "" }, expectedVersion),
    decision: "no_go",
    decision_reason: tomada.motivo,
  };
}

export function DecidirGoNoGo({
  etiqueta = "Decidir",
  fija = null,
  guardando,
  onGuardar,
  variant = "tinted",
  className,
  align = "end",
  sobre,
}: {
  etiqueta?: string;
  /** La decisión que ya dice el botón («Go», «No-Go»): la capa solo pregunta el motivo. */
  fija?: DecisionTomada | null;
  guardando: boolean;
  /** `alGuardar` se llama cuando la API confirma: es lo que cierra la capa. */
  onGuardar: (decision: Decision, alGuardar: () => void) => void;
  /** `quiet` en una fila en reposo; con tinte cuando es el paso que toca. */
  variant?: ButtonProps["variant"];
  className?: string;
  /** A qué borde del botón se alinea la capa: `start` cuando el botón está a la izquierda. */
  align?: "start" | "end";
  /** De qué oportunidad es, para quien oye el botón fuera de su tarjeta. */
  sobre?: string;
}) {
  const [abierto, setAbierto] = React.useState(false);
  const [decision, setDecision] = React.useState<DecisionTomada | null>(fija);
  const [motivo, setMotivo] = React.useState("");
  const [codigo, setCodigo] = React.useState<CausaRetirada | null>(null);
  // La causa elegida ya es un motivo: escribir más es opcional, salvo con «Otro».
  const causa = decision === "no_go" ? codigo : null;
  const etiquetaCausa = MOTIVOS_RETIRADA.find((opcion) => opcion.codigo === causa && causa !== "otro")?.etiqueta;
  const texto = motivo.trim() || (etiquetaCausa ?? "");
  const tomada: Decision | null = !texto
    ? null
    : decision === "go"
      ? { decision, motivo: texto }
      : causa
        ? { decision: "no_go", motivo: texto, codigo: causa }
        : null;

  const guardar = (event: React.FormEvent) => {
    event.preventDefault();
    if (!tomada) return;
    onGuardar(tomada, () => {
      setAbierto(false);
      setDecision(fija);
      setMotivo("");
      setCodigo(null);
    });
  };

  return (
    <Popover open={abierto} onOpenChange={setAbierto}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant={variant}
          size="sm"
          className={className}
          aria-label={sobre ? `${etiqueta}: ${sobre}` : undefined}
          // Dentro de una fila que se selecciona al pulsarla, el botón no tiene
          // por qué seleccionarla.
          onClick={(event) => event.stopPropagation()}
        >
          {etiqueta}
        </Button>
      </PopoverTrigger>
      <PopoverContent
        align={align}
        aria-label={fija ? etiqueta : "Decisión"}
        className="w-[320px] max-w-[calc(100vw-2rem)] p-3"
        // La capa se pinta fuera de la fila pero sus eventos burbujean por el
        // árbol de React hasta ella.
        onClick={(event) => event.stopPropagation()}
        onDoubleClick={(event) => event.stopPropagation()}
      >
        <form onSubmit={guardar} className="space-y-2">
          <h3 className="text-tf-body font-semibold">{fija ? etiqueta : "Decisión"}</h3>
          {fija ? null : (
            <div className="flex gap-1.5">
              {OPCIONES.map((opcion) => (
                <button
                  key={opcion}
                  type="button"
                  aria-pressed={decision === opcion}
                  onClick={() => setDecision(opcion)}
                  className={cn(
                    "tf-pressable text-tf-body h-8 flex-1 rounded-md border px-4 font-semibold",
                    decision === opcion
                      ? opcion === "go"
                        ? "border-success/50 bg-success/10 text-success"
                        : "border-destructive/50 bg-destructive/10 text-destructive"
                      : "border-input text-muted-foreground hover:text-foreground",
                  )}
                >
                  {decisionLabel(opcion)}
                </button>
              ))}
            </div>
          )}
          {decision === "no_go" ? <SelectorCausa codigo={codigo} onElegir={setCodigo} disabled={guardando} /> : null}
          <Textarea
            aria-label="Motivo de la decisión"
            rows={2}
            value={motivo}
            onChange={(event) => setMotivo(event.target.value)}
            placeholder={
              decision === "no_go" && causa !== "otro"
                ? "Algo que añadir (opcional)"
                : "Por qué se va o no se va a esta licitación"
            }
            maxLength={2000}
          />
          <div className="flex items-center gap-2">
            <p aria-live="polite" className="text-tf-micro text-muted-foreground flex-1">
              {decision === "no_go"
                ? causa === "otro" && !texto
                  ? "Con «Otro», escribe el motivo para poder guardar."
                  : "La oportunidad se retira y sale de la agenda. No se puede reabrir."
                : decision === "go"
                  ? `${texto ? "" : "Escribe el motivo para guardar. "}Pasa a «${statusLabel("preparing")}».`
                  : "El GO y el NO-GO exigen motivo."}
            </p>
            <Button type="submit" size="sm" disabled={!tomada || guardando}>
              {guardando ? "Guardando…" : "Guardar decisión"}
            </Button>
          </div>
        </form>
      </PopoverContent>
    </Popover>
  );
}
