import { cn } from "@/lib/utils";

/** El alto del dibujo de un reparto. */
export const ALTO = 64;

export const pct = (x: number) => `${(x * 100).toFixed(2)}%`;

/** Un extremo del filtro: se arrastra con el dibujo y, con el teclado, tramo a tramo. */
export function Tirador({
  x,
  puesto,
  nombre,
  valor,
  texto,
  topes,
  zona,
  onMover,
}: {
  x: number;
  puesto: boolean;
  /** Hasta dónde se coge a cada lado, en píxeles. */
  zona: number;
  nombre: string;
  valor: number;
  texto: string;
  topes: readonly [number, number];
  onMover: (casilla: number) => void;
}) {
  return (
    <svg
      x={pct(x)}
      role="slider"
      tabIndex={0}
      aria-label={nombre}
      aria-valuemin={topes[0]}
      aria-valuemax={topes[1]}
      aria-valuenow={valor}
      aria-valuetext={texto}
      className="group cursor-ew-resize overflow-visible focus:outline-none"
      onKeyDown={(event) => {
        const paso = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, Home: -Infinity, End: Infinity }[
          event.key
        ];
        if (!paso) return;
        event.preventDefault();
        event.stopPropagation();
        const casilla = Math.max(topes[0], Math.min(topes[1], valor + paso));
        // En el tope no se mueve: aplicarlo redondearía lo que se hubiera escrito a mano.
        if (casilla !== valor) onMover(casilla);
      }}
    >
      {/* Lo que se coge, también por fuera del dibujo: el primer y el último extremo caen en su borde. */}
      <rect x={-zona} width={zona * 2} height={ALTO} fill="transparent" />
      <line y1="0" y2={ALTO} className={cn("stroke-foreground", !puesto && "opacity-60")} strokeWidth="1.5" />
      {/* Hueco sin filtro y lleno con él, siempre con su filete: cae sobre el fondo o sobre la barra de color. */}
      <rect
        x="-3.5"
        y={ALTO / 2 - 9}
        width="7"
        height="18"
        rx="3.5"
        strokeWidth="1.5"
        className={cn(
          "group-focus-visible:stroke-ring group-focus-visible:stroke-[3px]",
          puesto ? "fill-foreground stroke-background" : "fill-background stroke-foreground",
        )}
      />
    </svg>
  );
}
