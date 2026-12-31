import { Skeleton } from "@/components/ui/skeleton";
import { medidas } from "@/lib/medidas";
import { cn } from "@/lib/utils";
import type { Parada } from "../../_lib/pestanas";

export interface Cartel {
  parada: Parada;
  pregunta: string;
  /** `null` mientras llega. */
  respuesta: string | null;
}

const ANCHO = 1000;
const ALTO = 300;
/** Dónde pisa el camino en cada parada, desde arriba, y cuánto levanta su cartel. */
const PIES = [232, 188, 244, 206];
const PALOS = [70, 118, 60, 96];
/** Los radios del punto que marca el pie de cada cartel. */
const PUNTO = 7;
const PUNTO_ABIERTO = 10;

/** El camino pasa llano por cada parada: el cartel queda bien clavado aunque el ancho cambie. */
function senda(paradas: number): string {
  const puntos = [
    [0, 262],
    ...PIES.slice(0, paradas).map((y, i) => [((i + 0.5) / paradas) * ANCHO, y]),
    [ANCHO, (PIES[paradas - 1] ?? 0) - 10],
  ];
  return puntos
    .map(([x, y], i) => {
      if (i === 0) return `M${x} ${y}`;
      const [antesX = 0, antesY = 0] = puntos[i - 1] ?? [];
      const medio = (antesX + (x ?? 0)) / 2;
      return `C${medio} ${antesY} ${medio} ${y} ${x} ${y}`;
    })
    .join("");
}

/** La vida de una oferta: un sendero con un cartel por cada cosa que decide el equipo. */
export function Camino({
  carteles,
  abierta,
  onAbrir,
}: {
  carteles: Cartel[];
  abierta: Parada;
  onAbrir: (parada: Parada) => void;
}) {
  const camino = senda(carteles.length);
  return (
    // En una pantalla baja el paisaje se hunde y los palos se acortan: el editor tiene que verse.
    <div className="relative md:h-82.5 md:overflow-hidden [@media(min-width:48rem)_and_(max-height:60rem)]:h-56">
      <div className="md:absolute md:inset-x-0 md:bottom-0 [@media(min-width:48rem)_and_(max-height:60rem)]:-bottom-10">
        <svg
          viewBox={`0 0 ${ANCHO} ${ALTO}`}
          preserveAspectRatio="none"
          aria-hidden="true"
          className="absolute inset-x-0 bottom-0 h-75 w-full max-md:hidden"
        >
          <path
            className="fill-cumbre-base"
            d="M0 98C90 88 180 176 300 168S470 84 610 96 780 142 860 112 950 92 1000 104V300H0Z"
          />
          <path
            className="fill-cumbre-honda"
            d="M0 226C130 160 210 150 340 172S560 236 690 206 890 150 1000 190V300H0Z"
          />
          <path className="fill-rio-1" d={`${camino}V${ALTO}H0Z`} />
          <path
            className="stroke-orilla fill-none"
            d={camino}
            strokeWidth={2.5}
            strokeDasharray="0 8"
            strokeLinecap="round"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
        <div
          role="group"
          aria-label="Paradas"
          className="relative grid grid-cols-2 gap-2 px-3 pb-4.5 md:auto-cols-fr md:grid-flow-col md:grid-cols-none md:items-end md:gap-6 md:px-7 md:pb-0"
        >
          {carteles.map(({ parada, pregunta, respuesta }, i) => {
            const abre = parada === abierta;
            const radio = abre ? PUNTO_ABIERTO : PUNTO;
            return (
              <div
                key={parada}
                ref={medidas({ "--pie": `${ALTO - (PIES[i] ?? 0) - radio}px`, "--palo": `${PALOS[i]}px` })}
                className="md:pb-(--pie)"
              >
                <button
                  type="button"
                  aria-pressed={abre}
                  onClick={() => onAbrir(parada)}
                  className={cn(
                    "h-full min-h-19 w-full cursor-pointer rounded-md px-3 py-2.5 text-left transition-colors md:min-h-21 md:px-4.5",
                    abre ? "bg-rail-foreground text-rail" : "bg-rio-2 hover:bg-rio-1",
                  )}
                >
                  <span className="text-tf-body block">{pregunta}</span>{" "}
                  {respuesta === null ? (
                    <Skeleton className="mt-1.5 h-5 w-24" />
                  ) : (
                    <span className="font-display text-tf-lede lg:text-tf-title block font-semibold text-balance">
                      {respuesta}
                    </span>
                  )}
                </button>
                <span
                  aria-hidden="true"
                  className={cn(
                    "mx-auto block h-(--palo) w-1 transition-colors max-md:hidden [@media(max-height:60rem)]:h-[calc(var(--palo)/2)]",
                    abre ? "bg-rail-foreground" : "bg-rio-2",
                  )}
                />
                <span
                  aria-hidden="true"
                  className={cn(
                    "relative mx-auto block rounded-full transition-colors max-md:hidden",
                    abre ? "bg-sol -mt-2.5 size-5" : "bg-rail-foreground -mt-1.75 size-3.5",
                  )}
                />
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
