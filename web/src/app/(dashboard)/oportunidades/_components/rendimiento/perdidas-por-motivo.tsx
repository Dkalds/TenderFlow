"use client";

/**
 * F3.1 — por qué se pierde, y por qué no se va. La API sólo publica cada
 * reparto con un mínimo de cierres (`perdidas_n_minimo`); por debajo se dice
 * cuántos faltan en vez de enseñar porcentajes sobre dos casos.
 */
import { BarraPct } from "@/components/console/dibujos";
import { Panel, PanelTitle } from "@/components/console/panel";
import type { PursuitMetrics } from "@/hooks/use-pursuits";
import { etiquetaMotivo, repartoPerdidas, repartoRetiradas, type RepartoPerdidas } from "@/lib/motivos-perdida";
import { CABECERA_COLUMNA } from "@/components/ui/table";
import { cn, formatNumber } from "@/lib/utils";

/**
 * Sin muestra en ninguno de los dos repartos, la frase que lo dice: dos paneles
 * con el mismo texto son una. `null` en cuanto hay alguno que pintar.
 */
export function faltanCierres(metrics: PursuitMetrics): React.ReactNode {
  const perdidas = repartoPerdidas(metrics);
  const retiradas = repartoRetiradas(metrics);
  if (perdidas.estado !== "insuficiente" || retiradas.estado !== "insuficiente") return null;
  return (
    <div>
      <PanelTitle title="Pérdidas y retiradas por motivo" />
      <p role="status" className="text-tf-meta text-muted-foreground leading-normal">
        Cada reparto sale a partir de {perdidas.minimo} cierres. Llevas {formatNumber(perdidas.perdidas)}{" "}
        {perdidas.perdidas === 1 ? "pérdida" : "pérdidas"} y {formatNumber(retiradas.perdidas)}{" "}
        {retiradas.perdidas === 1 ? "retirada" : "retiradas"}.
      </p>
    </div>
  );
}

export function CierresPorMotivo({ metrics }: { metrics: PursuitMetrics }) {
  const perdidas = repartoPerdidas(metrics);
  const retiradas = repartoRetiradas(metrics);
  return (
    <>
      <PorMotivo
        titulo="Pérdidas por motivo"
        unidad="Pérdidas"
        reparto={perdidas}
        color="hsl(var(--destructive) / 0.7)"
      />
      <PorMotivo
        titulo="Retiradas por motivo"
        unidad="Retiradas"
        reparto={retiradas}
        color="hsl(var(--muted-foreground) / 0.7)"
      />
    </>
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
      <PanelTitle title={titulo} />
      {reparto.estado === "insuficiente" ? (
        <p role="status" className="text-tf-meta text-muted-foreground leading-normal">
          El reparto sale a partir de {reparto.minimo} {unidad.toLowerCase()}; hay {formatNumber(reparto.perdidas)}.
        </p>
      ) : (
        <table className="text-tf-meta w-full">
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
              <tr key={fila.motivo} className="border-divider border-t">
                <td className="py-1.5 pr-3">{etiquetaMotivo(fila.motivo)}</td>
                <td aria-hidden="true" className="align-middle">
                  <BarraPct pct={fila.pct * 100} color={color} />
                </td>
                <td className="tf-tnum py-1.5 text-right">{formatNumber(fila.n)}</td>
                <td className="tf-tnum py-1.5 text-right">{Math.round(fila.pct * 100)} %</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  );
}
