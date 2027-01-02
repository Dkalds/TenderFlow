"use client";

/**
 * F3.1 — por qué se pierde y, en el mismo sitio, por qué no se va. La API sólo
 * publica cada reparto con un mínimo de cierres (`perdidas_n_minimo`); por
 * debajo se dice cuántos hay en vez de enseñar un reparto de dos casos.
 */
import { BarraPct } from "@/components/console/dibujos";
import { Panel, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import type { PursuitMetrics } from "@/hooks/use-pursuits";
import { etiquetaMotivo } from "@/lib/motivos-perdida";
import { formatNumber } from "@/lib/utils";
import { repartoPerdidas, repartoRetiradas } from "../../_lib/embudo";

export type CausaCierre = "perdidas" | "retiradas";

const TITULO: Record<CausaCierre, string> = {
  perdidas: "Por qué pierdes",
  retiradas: "Por qué te retiras",
};

/** El reparto con el que se abre: el de pérdidas, salvo que solo haya muestra en el otro. */
export function causaDeEntrada(metrics: PursuitMetrics): CausaCierre {
  return repartoPerdidas(metrics).estado === "insuficiente" && repartoRetiradas(metrics).estado === "publicable"
    ? "retiradas"
    : "perdidas";
}

export function PorQue({
  metrics,
  causa,
  onCausa,
}: {
  metrics: PursuitMetrics;
  causa: CausaCierre;
  onCausa: (causa: CausaCierre) => void;
}) {
  const reparto = causa === "perdidas" ? repartoPerdidas(metrics) : repartoRetiradas(metrics);
  const otra = causa === "perdidas" ? "retiradas" : "perdidas";
  return (
    <Panel>
      <PanelTitle
        title={TITULO[causa]}
        actions={
          <Button
            type="button"
            variant="link"
            size="sm"
            className="diana-tactil -my-1.5 px-0"
            onClick={() => onCausa(otra)}
          >
            Ver {otra}
          </Button>
        }
      />
      {reparto.estado === "insuficiente" ? (
        <p role="status" className="text-tf-body text-muted-foreground">
          {reparto.perdidas === 0
            ? `Ninguna ${causa === "perdidas" ? "perdida" : "retirada"} en este periodo.`
            : `Los motivos salen a partir de ${reparto.minimo} ${causa}; hay ${formatNumber(reparto.perdidas)}.`}
        </p>
      ) : (
        <ul aria-label={TITULO[causa]} className="space-y-4">
          {reparto.filas.map((fila) => (
            <li key={fila.motivo}>
              <p className="text-tf-body flex justify-between gap-3 font-medium">
                {etiquetaMotivo(fila.motivo)}
                <span className="tf-tnum font-semibold">
                  {formatNumber(fila.n)}
                  <span className="sr-only">, {Math.round(fila.pct * 100)} %</span>
                </span>
              </p>
              <BarraPct
                // Sobre el mayor, para que la primera llene su carril y el resto se compare con ella.
                pct={(fila.n / reparto.filas[0].n) * 100}
                color={fila.n === reparto.filas[0].n ? "hsl(var(--primary))" : "hsl(var(--primary) / 0.45)"}
                className="mt-1.5 h-3"
              />
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
