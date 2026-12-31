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
  onMover,
}: {
  x: number;
  puesto: boolean;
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
      <g className={cn("transition-opacity", !puesto && "opacity-45 group-focus-visible:opacity-100")}>
        <line y1="0" y2={ALTO} className="stroke-foreground" strokeWidth="1.5" />
        <rect
          x="-3.5"
          y={ALTO / 2 - 9}
          width="7"
          height="18"
          rx="3.5"
          className="fill-foreground group-focus-visible:stroke-ring group-focus-visible:stroke-[3px]"
        />
      </g>
    </svg>
  );
}
