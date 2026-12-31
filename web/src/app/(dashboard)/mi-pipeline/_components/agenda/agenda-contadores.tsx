"use client";

/**
 * Encima del abanico y de la lista: hasta cinco contadores que **además
 * filtran** (solo los que tienen algo), y el aviso de recorte.
 *
 * Son botones que se leen como una frase («2 por decidir») y contestan a la
 * pregunta siguiente, «¿cuáles?»: el abanico las enciende y la lista deja solo
 * esas.
 *
 * El número de cada uno lo calcula la API sobre el ámbito pedido y **es el
 * recuento de filas que lo llevan** en `cuenta_en`. Cada contador mide un reloj distinto
 * —el plazo externo, la acción interna, la decisión sin tomar, la oportunidad
 * sin siguiente paso y la que hay que cerrar—, así que van separados y no en un
 * total (ver `PipelineAgendaContadores`).
 *
 * El aviso existe porque unos contadores que describen una lista recortada no
 * son totales, y decirlo es la mitad del invariante (ADR-014).
 */

import { cn, formatCompactCurrency, formatNumber } from "@/lib/utils";
import { Aviso } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import type { PipelineAgenda } from "@/hooks/use-pursuits";
import type { Agenda } from "../../_hooks/use-agenda";
import { CONTADORES } from "./agenda-meta";

const TONO = { destructive: "text-destructive", warning: "text-warning" } as const;

/** Qué se quedó fuera de la lista, en el orden en que la API la recorta. */
function recortes(data: PipelineAgenda): string[] {
  const partes: string[] = [];
  if (data.pursuits_truncados) partes.push("hay más oportunidades que las listadas");
  if (data.tareas_truncadas) partes.push("hay más tareas que las listadas");
  if (data.senales_truncadas) partes.push("hay más señales que las listadas");
  return partes;
}

const FRANJA = "flex flex-none flex-wrap gap-2 empty:hidden";

export function AgendaContadores({ agenda }: { agenda: Agenda }) {
  const { data, isLoading, filtro } = agenda;
  const contadores = data?.contadores;
  const recortada = data ? recortes(data) : [];

  return (
    <>
      {isLoading ? (
        <div className={FRANJA}>
          {Array.from({ length: 3 }, (_, index) => (
            <Skeleton key={index} className="h-9 w-36 rounded-md" />
          ))}
        </div>
      ) : contadores ? (
        <div role="group" aria-label="Filtrar compromisos" className={FRANJA}>
          {CONTADORES.map((contador) => {
            const n = contadores[contador.key];
            const on = filtro === contador.key;
            // A cero no hay filas que filtrar; encendido se queda para poder
            // apagarlo aunque su número haya bajado mientras tanto.
            if (n === 0 && !on) return null;
            // La API suma los importes sin publicar como cero: «0 €» diría que
            // no hay nada en juego, cuando lo que pasa es que no se sabe.
            const importe =
              contador.key === "plazo_semana" && contadores.plazo_semana_importe_eur
                ? formatCompactCurrency(contadores.plazo_semana_importe_eur)
                : null;
            return (
              <button
                key={contador.key}
                type="button"
                aria-pressed={on}
                onClick={() => agenda.alternarFiltro(contador.key)}
                className={cn(
                  "tf-pressable diana-tactil text-tf-meta flex min-h-9 items-center gap-2 rounded-md border px-3 text-left font-medium",
                  on
                    ? "border-primary-line-strong bg-primary-selected text-primary"
                    : "border-divider bg-card text-muted-foreground hover:border-primary-line hover:text-foreground",
                )}
              >
                <span
                  className={cn(
                    "tf-tnum font-display text-tf-title font-semibold",
                    !on && n > 0 && (contador.tono ? TONO[contador.tono] : "text-foreground"),
                  )}
                >
                  {formatNumber(n)}
                </span>{" "}
                <span>{(n === 1 && contador.una) || contador.frase}</span>
                {importe && (
                  <>
                    {" "}
                    <span className="tf-tnum text-foreground whitespace-nowrap">{importe}</span>
                  </>
                )}
              </button>
            );
          })}
        </div>
      ) : null}

      {recortada.length > 0 && (
        <Aviso tone="warning" className="flex-none">
          Agenda parcial: {recortada.join(", ")}. Los contadores cuentan solo lo listado.
        </Aviso>
      )}
    </>
  );
}
