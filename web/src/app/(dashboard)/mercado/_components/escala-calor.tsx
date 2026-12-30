import { cn, formatNumber } from "@/lib/utils";

/**
 * La escala de los mapas de calor de Mercado: un solo tono en cinco escalones,
 * como las tintas de un mapa físico.
 *
 * Va por escalones y no continua porque entre el 57 % y el 88 % de intensidad
 * ninguna de las dos tintas llega a 4,5 de contraste sobre el tinte: el salto
 * del 50 % al 90 % se salta ese tramo.
 */
const ESCALONES = [
  { hasta: 0.1, clase: "bg-primary-selected text-foreground" },
  { hasta: 0.25, clase: "bg-primary-ramp-1 text-foreground" },
  { hasta: 0.5, clase: "bg-primary-ramp-2 text-foreground" },
  { hasta: 0.75, clase: "bg-primary-line-strong text-foreground" },
  { hasta: 1, clase: "bg-primary-ramp-4 text-primary-foreground" },
] as const;

const VACIA = "bg-muted/40";

/** Fondo y tinta de la celda de `valor` cuando la mayor vale `max`. */
export function claseCalor(valor: number, max: number): string {
  if (max <= 0 || valor <= 0) return VACIA;
  return (ESCALONES.find((e) => valor / max <= e.hasta) ?? ESCALONES[ESCALONES.length - 1]).clase;
}

/** De la celda vacía a la más llena, en el orden en que se pintan. */
export function LeyendaCalor({ max, className }: { max: number; className?: string }) {
  return (
    <div className={cn("text-tf-meta text-muted-foreground flex items-center gap-2", className)}>
      <span>0</span>
      <span aria-hidden="true" className="flex gap-0.5">
        {[VACIA, ...ESCALONES.map((e) => e.clase)].map((clase) => (
          <span key={clase} className={cn("h-3 w-6 rounded-sm", clase)} />
        ))}
      </span>
      <span className="tf-tnum">{formatNumber(max)}</span>
    </div>
  );
}
