import { Panel, PanelTitle } from "@/components/console/panel";
import { cn, formatNumber, formatPercent } from "@/lib/utils";

const CASILLAS = Array.from({ length: 100 }, (_, i) => i);

/** Cuánto se llevan los diez primeros, en cien casillas: las llenas son las suyas. */
export function Concentracion({
  pct,
  organos,
  deQue,
  titular,
}: {
  /** Entero, el mismo que dice el titular. */
  pct: number;
  organos: number;
  deQue: string;
  titular: string;
}) {
  return (
    <section aria-labelledby="concentracion">
      <Panel>
        <PanelTitle as="h2" id="concentracion" title="Concentración" className="mb-0" />
        <p className="text-tf-meta text-muted-foreground">Cada casilla es el 1% {deQue}</p>
        <div className="mt-3 flex items-center gap-5">
          {/* Una imagen con su texto: las casillas no son elementos que recorrer. */}
          <div role="img" aria-label={titular} className="grid w-40 flex-none grid-cols-10 gap-0.5">
            {CASILLAS.map((i) => (
              <span key={i} className={cn("aspect-square rounded-xs", i < pct ? "bg-primary" : "bg-muted")} />
            ))}
          </div>
          <div className="text-tf-body space-y-1">
            <p className="font-display text-tf-hero text-primary font-semibold tabular-nums">{formatPercent(pct, 0)}</p>
            <p>los 10 primeros</p>
            <p className="text-muted-foreground">
              Los otros {formatNumber(organos - 10)}, el {formatPercent(100 - pct, 0)}
            </p>
          </div>
        </div>
      </Panel>
    </section>
  );
}
