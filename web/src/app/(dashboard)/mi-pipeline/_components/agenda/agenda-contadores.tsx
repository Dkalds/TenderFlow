"use client";

/**
 * La franja de la agenda: hasta cinco contadores que **además filtran** (solo
 * los que tienen algo), y el aviso de recorte.
 *
 * Son botones con aspecto de cifra: contestan a la pregunta siguiente («¿cuáles
 * son esas siete?») sin salir de la lista.
 *
 * El número de cada uno lo calcula la API sobre el ámbito pedido y **es el
 * recuento de filas que lo llevan** en `cuenta_en`: pulsar «Sin próxima
 * acción · 2» deja exactamente esas dos. Cada contador mide un reloj distinto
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

const REJILLA =
  "grid flex-none grid-cols-2 gap-2 empty:hidden md:grid-cols-[repeat(auto-fit,minmax(10rem,1fr))] md:gap-3";

export function AgendaContadores({ agenda }: { agenda: Agenda }) {
  const { data, isLoading, filtro } = agenda;
  const contadores = data?.contadores;
  const recortada = data ? recortes(data) : [];

  return (
    <>
      {isLoading ? (
        <div className={REJILLA}>
          {Array.from({ length: 4 }, (_, index) => (
            <Skeleton key={index} className="h-[72px] rounded-xl" />
          ))}
        </div>
      ) : contadores ? (
        <div role="group" aria-label="Filtrar compromisos" className={REJILLA}>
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
                  // La última impar ocupa la fila entera en móvil, en una línea:
                  // sin eso queda un hueco a su lado.
                  "tf-pressable text-tf-meta flex min-w-0 flex-col justify-between gap-1 rounded-xl border px-3.5 py-2.5 text-left font-medium max-md:last:odd:col-span-2 max-md:last:odd:flex-row max-md:last:odd:items-center",
                  on
                    ? "border-primary-line-strong bg-primary-selected text-primary"
                    : "border-divider bg-card text-muted-foreground hover:border-primary-line hover:text-foreground",
                )}
              >
                {/* El rótulo delante y la cifra detrás, como en las pestañas:
                    «5 Por cerrar» se leía como una frase mal concordada. */}
                <span className="leading-tight">{contador.label}</span>
                <span className="flex items-baseline gap-2">
                  <span
                    className={cn(
                      "tf-tnum font-display text-tf-display font-semibold",
                      !on && n > 0 && (contador.tono ? TONO[contador.tono] : "text-foreground"),
                    )}
                  >
                    {formatNumber(n)}
                  </span>
                  {importe && <span className="tf-tnum truncate">{importe}</span>}
                </span>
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
