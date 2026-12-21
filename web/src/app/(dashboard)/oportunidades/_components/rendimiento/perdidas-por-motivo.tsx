"use client";

/**
 * F3.1 — por qué se pierde, y por qué no se va. La API sólo publica cada
 * reparto con un mínimo de cierres (`perdidas_n_minimo`); por debajo se dice
 * cuántos faltan en vez de enseñar porcentajes sobre dos casos.
 */
import { BarraPct } from "@/components/console/dibujos";
import { Panel, PanelTitle } from "@/components/console/panel";
import type { PursuitMetrics } from "@/hooks/use-pursuits";
import {
  etiquetaMotivo,
  repartoPerdidas,
  repartoRetiradas,
  type RepartoPerdidas,
} from "@/lib/motivos-perdida";
import { CABECERA_COLUMNA } from "@/components/ui/table";
import { cn, formatNumber } from "@/lib/utils";

/* «En la ventana» y no «histórico»: desde que la vista tiene selector de
   periodo, el backend cuenta los cierres del periodo pedido. */

export function PerdidasPorMotivo({ metrics }: { metrics: PursuitMetrics }) {
  return (
    <PorMotivo
      titulo="Pérdidas por motivo"
      unidad="Pérdidas"
      reparto={repartoPerdidas(metrics)}
      color="hsl(var(--destructive) / 0.7)"
    />
  );
}

export function RetiradasPorMotivo({ metrics }: { metrics: PursuitMetrics }) {
  return (
    <PorMotivo
      titulo="Retiradas por motivo"
      unidad="Retiradas"
      reparto={repartoRetiradas(metrics)}
      color="hsl(var(--muted-foreground) / 0.7)"
    />
  );
}

function PorMotivo({
  titulo,
  unidad,
  reparto,
  color,
}: {
  titulo: string;
  unidad: "Pérdidas" | "Retiradas";
  reparto: RepartoPerdidas;
  color: string;
}) {
  return (
    <Panel>
      <PanelTitle title={titulo} hint="Cerradas en la ventana" />
      {reparto.estado === "insuficiente" ? (
        <p role="status" className="text-tf-meta leading-normal text-muted-foreground">
          El reparto se publica a partir de {reparto.minimo} {unidad.toLowerCase()} cerradas; hay{" "}
          {formatNumber(reparto.perdidas)}. Por debajo, el porcentaje diría más de la casualidad
          que del equipo.
        </p>
      ) : (
        <table className="w-full text-tf-meta">
          <caption className="sr-only">{titulo}</caption>
          <thead>
            <tr className="text-left">
              <th scope="col" className={cn(CABECERA_COLUMNA, "w-[9rem] pb-1.5")}>
                Motivo
              </th>
              {/* La barra repite el porcentaje: la columna no se anuncia. */}
              <td aria-hidden="true" />
              <th scope="col" className={cn(CABECERA_COLUMNA, "w-[4.5rem] pb-1.5 text-right")}>
                {unidad}
              </th>
              <th scope="col" className={cn(CABECERA_COLUMNA, "w-[3.5rem] pb-1.5 text-right")}>
                %
              </th>
            </tr>
          </thead>
          <tbody>
            {reparto.filas.map((fila) => (
              <tr key={fila.motivo} className="border-t border-divider">
                <td className="py-1.5 pr-3">{etiquetaMotivo(fila.motivo)}</td>
                <td aria-hidden="true" className="align-middle">
                  <BarraPct pct={fila.pct * 100} color={color} />
                </td>
                <td className="tf-tnum py-1.5 text-right">{formatNumber(fila.n)}</td>
                <td className="tf-tnum py-1.5 text-right">
                  {Math.round(fila.pct * 100)} %
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  );
}
