import { BarraPct } from "@/components/console/dibujos";
import { cn } from "@/lib/utils";

/* Los pesos globales (`SCORING_WEIGHTS`, config/settings_analitica.py). Van
   también en prosa en /metodologia: si cambian allí, cambian aquí. */
const PESOS = [
  { dimension: "Importe", peso: 20, tinta: "bg-primary-ramp-4" },
  { dimension: "Plazo", peso: 15, tinta: "bg-primary-ramp-3" },
  { dimension: "Competencia", peso: 20, tinta: "bg-primary-ramp-4" },
  { dimension: "Margen", peso: 20, tinta: "bg-primary-ramp-4" },
  { dimension: "Afinidad", peso: 15, tinta: "bg-primary-ramp-3" },
  { dimension: "Señal técnica", peso: 10, tinta: "bg-primary-ramp-2" },
];

/* Los cortes de `_band` (services/analytics/_scoring_core.py). */
const BANDAS = [
  { banda: "Descarte", corte: "Menos de 25", clase: "h-9 bg-cota-skip text-cota-skip-foreground" },
  { banda: "Tibia", corte: "Desde 25", clase: "h-16 bg-cota-cold text-cota-cold-foreground" },
  { banda: "Atractiva", corte: "Desde 50", clase: "h-24 bg-cota-warm text-cota-warm-foreground" },
  { banda: "Caliente", corte: "Desde 75", clase: "h-36 bg-cota-hot text-cota-hot-foreground" },
];

/** Cómo se reparten los 100 puntos y en qué banda cae el resultado. */
export function FiguraScoring({ className }: { className?: string }) {
  return (
    <div className={cn("grid gap-x-14 gap-y-12 lg:grid-cols-[minmax(0,8fr)_minmax(0,5fr)]", className)}>
      <figure className="min-w-0">
        <figcaption className="text-sm font-semibold">Seis dimensiones que suman 100 puntos</figcaption>
        <ul className="mt-5 grid grid-cols-1 gap-x-1 gap-y-3 sm:grid-cols-[20fr_15fr_20fr_20fr_15fr_10fr]">
          {PESOS.map(({ dimension, peso, tinta }) => (
            <li
              key={dimension}
              className="grid grid-cols-[7rem_minmax(0,1fr)_2rem] items-center gap-x-3 sm:flex sm:flex-col-reverse sm:items-stretch sm:justify-end"
            >
              {/* `min-h`: «Señal técnica» parte en dos renglones y sin él su bloque quedaba más alto que los demás. */}
              <span className="text-muted-foreground text-tf-body sm:mt-0.5 sm:min-h-10">{dimension}</span>
              <BarraPct pct={peso * 5} className="sm:hidden" />
              <span className="font-display tf-tnum text-tf-title text-right font-semibold sm:mt-3 sm:text-left">
                {peso}
              </span>
              <span aria-hidden="true" className={cn("hidden h-24 sm:block", tinta)} />
            </li>
          ))}
        </ul>
      </figure>
      <figure className="min-w-0">
        <figcaption className="text-sm font-semibold">La puntuación, de 0 a 100, cae en una banda</figcaption>
        <ol className="mt-5 grid grid-cols-4 items-end gap-x-1">
          {BANDAS.map(({ banda, corte, clase }) => (
            <li key={banda}>
              <span
                className={cn(
                  "text-tf-meta sm:text-tf-body flex items-end rounded-t-md px-2 pb-2 font-semibold",
                  clase,
                )}
              >
                {banda}
              </span>
              <span className="text-muted-foreground text-tf-meta tf-tnum mt-2 block">{corte}</span>
            </li>
          ))}
        </ol>
      </figure>
    </div>
  );
}
