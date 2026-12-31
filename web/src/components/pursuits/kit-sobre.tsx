import { cn } from "@/lib/utils";

const ANCHO = 250;
const HOJA = 36;

/**
 * El sobre se llena según se marcan documentos: los listos asoman enteros y los
 * que faltan se quedan en hueco. El recuento va escrito al lado.
 */
function SobreDibujado({ listos, total }: { listos: number; total: number }) {
  const paso = Math.min(46, 196 / Math.max(1, total - 1));
  return (
    <svg aria-hidden="true" viewBox={`0 0 ${ANCHO} 104`} className="w-36 flex-none sm:w-56">
      <path d="M4 52 125 10 246 52v48H4z" className="fill-primary-line" />
      {Array.from({ length: total }, (_, i) => {
        const lista = i < listos;
        return (
          <rect
            key={i}
            x={(ANCHO - HOJA) / 2 + (i - (total - 1) / 2) * paso}
            y="8"
            width={HOJA}
            height="70"
            rx="3"
            strokeWidth="2"
            strokeDasharray={lista ? undefined : "4 3"}
            className={cn(
              "transition-[translate,fill,stroke] duration-300",
              lista ? "fill-accent stroke-primary" : "fill-card stroke-muted-foreground translate-y-3",
            )}
          />
        );
      })}
      <path d="M4 52 108 84q17 5 34 0L246 52v46a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4z" className="fill-rio-5" />
      <path d="m4 100 88-22M246 100l-88-22" fill="none" className="stroke-rio-1" strokeWidth="2" />
    </svg>
  );
}

/** De qué sobre se trata, cómo de lleno está y, debajo, sus documentos. */
export function KitSobre({
  letra,
  titulo,
  listos,
  total,
  children,
}: {
  /** Sin letra no es un sobre: son los que el pliego pide sin decir en cuál van. */
  letra?: string;
  titulo: string;
  listos: number;
  total: number;
  children: React.ReactNode;
}) {
  return (
    <section aria-label={letra ? `Sobre ${letra}` : titulo} className="border-divider-subtle not-first:border-t">
      <div className="flex items-end gap-5 px-4 py-4 md:px-5">
        {letra ? <SobreDibujado listos={listos} total={total} /> : null}
        <div className="min-w-0">
          {letra ? <p className="text-tf-body text-muted-foreground">Sobre {letra}</p> : null}
          <h2 className="font-display text-tf-title font-semibold">{titulo}</h2>
          <p className="text-tf-body mt-1">
            <strong className="font-display tf-tnum text-tf-lede font-semibold">
              {listos} de {total}
            </strong>{" "}
            {total === 1 ? "listo" : "listos"}
          </p>
        </div>
      </div>
      <ul className="divide-divider-subtle border-divider-subtle divide-y border-t">{children}</ul>
    </section>
  );
}
