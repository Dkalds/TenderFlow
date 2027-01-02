"use client";

import { Sitio } from "@/components/console/sitio";
import { type MemoriaDibujo, useValoresAnimados } from "@/hooks/use-valores-animados";
import { cn } from "@/lib/utils";
import {
  ABERTURA,
  arcoDe,
  cola,
  type Coordenada,
  costa,
  distancia,
  entornar,
  franjas,
  LIENZO,
  MARCAS,
  repartir,
  sitio,
  tierra,
} from "../../_lib/faro";

/** Una licitación dentro de un haz. */
export interface PuntoDeLuz {
  id: string;
  /** Hasta que cierra. */
  dias: number;
  rotulo: string;
  detalle: string;
  /** Espera por ti: va en amarillo. */
  espera?: boolean;
  elegido?: boolean;
  /** Con el rótulo siempre a la vista, no solo al pasar por encima. */
  rotulado?: boolean;
}

export interface Haz {
  id: string;
  /** `tenue`: encendido, pero se mira otro. */
  luz: "encendido" | "tenue" | "apagado";
  puntos: readonly PuntoDeLuz[];
}

/** De la orilla al fondo, como el río de Oportunidades; la última es la cola. */
const RELLENOS = ["fill-rio-1", "fill-rio-2", "fill-rio-3", "fill-rio-4"];
const CAPAS_TIERRA = [0, 14, 30, 48];
const CURVAS = [
  [26, 0.2],
  [58, 0.14],
  [98, 0.1],
  [146, 0.07],
  [204, 0.05],
] as const;

/** Puntos que se dibujan por haz: con más, se tapan unos a otros. La placa dice cuántos hay. */
export const TOPE_PUNTOS = 24;

const enX = (x: number) => `${(x / LIENZO.ancho) * 100}%`;
const enY = (y: number) => `${(y / LIENZO.alto) * 100}%`;

/**
 * El faro: un haz por regla y un punto por licitación, más lejos cuanto más falta
 * para que cierre.
 *
 * Es un dibujo de lo que ya dicen las placas y las listas, así que queda fuera
 * del árbol de accesibilidad y del tabulador; con el ratón, un punto lleva a su
 * licitación.
 */
export function FaroDibujo({
  haces,
  abertura = ABERTURA,
  memoria,
  onElegir,
}: {
  haces: readonly Haz[];
  /** Medio ángulo del conjunto; sin él, todo lo que ilumina el faro. */
  abertura?: number;
  /** La de la pantalla: el dibujo que sustituye a otro se abre o se cierra desde donde estaba. */
  memoria?: MemoriaDibujo;
  onElegir?: (id: string) => void;
}) {
  const [abierto] = useValoresAnimados([abertura], memoria);
  const arcos = haces.map((_, k) => arcoDe(k, haces.length, abierto));
  return (
    <div aria-hidden="true" className="absolute inset-0 max-xl:hidden">
      <svg viewBox={`0 0 ${LIENZO.ancho} ${LIENZO.alto}`} preserveAspectRatio="none" className="absolute size-full">
        {CURVAS.map(([mar, opacidad]) => (
          <path
            key={mar}
            d={costa(mar)}
            fill="none"
            className="stroke-orilla"
            strokeOpacity={opacidad}
            vectorEffect="non-scaling-stroke"
          />
        ))}
        {haces.map(({ id, luz }, k) => (
          <g key={id}>
            {[...franjas(arcos[k]), cola(arcos[k])].map((d, i) => (
              <path key={i} d={d} className="fill-rio-5" fillOpacity="0.4" />
            ))}
            <g
              className={cn(
                "transition-opacity duration-200",
                luz === "apagado" ? "opacity-0" : luz === "tenue" ? "opacity-25" : "opacity-100",
              )}
            >
              {franjas(arcos[k]).map((d, i) => (
                <path key={i} d={d} className={RELLENOS[i]} />
              ))}
              <path d={cola(arcos[k])} className="fill-rio-5" />
            </g>
          </g>
        ))}
        {CAPAS_TIERRA.map((adentro, i) => (
          <path
            key={adentro}
            d={tierra(adentro)}
            className={cn(RELLENOS[i], i === 0 && "stroke-orilla")}
            strokeWidth={i === 0 ? 3 : 0}
            vectorEffect="non-scaling-stroke"
          />
        ))}
      </svg>
      <Torre />
      {MARCAS.map(({ dias, texto }) => {
        const { x, y } = sitio(arcos[0]?.[0] ?? 0, distancia(dias));
        return (
          <Sitio key={dias} x={enX(x)} y={enY(y)}>
            <span className="text-tf-micro -translate-x-1/2 -translate-y-[130%] whitespace-nowrap">{texto}</span>
          </Sitio>
        );
      })}
      {haces.map(({ id, luz, puntos }, k) => {
        const visibles = puntos.slice(0, TOPE_PUNTOS);
        // Se reparten una vez, con el abanico ya abierto: repartidos a medio abrir, saltarían.
        const sitios = repartir(
          visibles.map(({ dias }) => dias),
          arcoDe(k, haces.length, abertura),
          visibles.some(({ rotulado }) => rotulado),
        ).map((donde) => ({ ...donde, ...entornar(donde, Math.sin(abierto) / Math.sin(abertura)) }));
        return visibles.map((punto, i) => (
          <Punto
            key={`${id}-${punto.id}`}
            punto={punto}
            sitio={sitios[i]}
            tenue={luz !== "encendido"}
            onElegir={onElegir}
          />
        ));
      })}
    </div>
  );
}

function Punto({
  punto,
  sitio: { x, y, holgado },
  tenue,
  onElegir,
}: {
  punto: PuntoDeLuz;
  sitio: Coordenada & { holgado: boolean };
  tenue: boolean;
  onElegir?: (id: string) => void;
}) {
  const { espera, elegido } = punto;
  // Un rótulo que pisaría a otro espera a que se pase por encima.
  const rotulado = punto.rotulado && holgado;
  return (
    <Sitio x={enX(x)} y={enY(y)} className={cn("hover:z-20", elegido && "z-10")}>
      <button
        type="button"
        tabIndex={-1}
        onClick={() => onElegir?.(punto.id)}
        className="group/punto pointer-events-auto relative grid size-4 flex-none -translate-1/2 cursor-pointer place-items-center"
      >
        <span
          className={cn(
            "border-rail rounded-full border-2",
            tenue ? "bg-rail-muted/70 size-3" : espera ? "bg-sol size-3.5" : "bg-rail-foreground size-3",
            elegido && "ring-sol/40 size-4.5 ring-4",
          )}
        />
        <span
          className={cn(
            "text-tf-micro pointer-events-none absolute w-max max-w-64 text-left leading-tight",
            espera && "text-sol",
            rotulado
              ? [
                  "top-1/2 flex -translate-y-1/2 gap-1.5",
                  // Los del fondo, hacia dentro: a su derecha se acaba el lienzo.
                  punto.dias > 30 ? "right-full pr-1.5" : "left-full pl-1.5",
                ]
              : [
                  "bg-rail top-full left-1/2 mt-1 flex -translate-x-1/2 flex-col rounded-sm px-2 py-1 transition-opacity",
                  !elegido && "opacity-0 group-hover/punto:opacity-100",
                ],
          )}
        >
          <span className="truncate font-semibold">{punto.rotulo}</span>
          <span className={cn("tf-tnum", rotulado ? "flex-none" : "truncate")}>{punto.detalle}</span>
        </span>
      </button>
    </Sitio>
  );
}

/** La torre, con la lámpara a la altura de donde nacen los haces. */
function Torre() {
  return (
    <svg
      viewBox="0 0 64 150"
      className="fill-rail-foreground absolute top-[44.4%] left-[47.48%] h-[37.2%] -translate-x-1/2"
    >
      <path d="M19 11Q32-4 45 11Z" />
      <rect x="22" y="11" width="20" height="15" className="fill-sol" />
      <rect x="15" y="26" width="34" height="5" rx="1.5" />
      <path d="M21 31H43L50 150H14Z" />
      <path d="M19.3 60H44.7L46.3 86H17.7Z" className="fill-rio-1" />
      <path d="M16.1 113H47.9L49.5 139H14.5Z" className="fill-rio-1" />
    </svg>
  );
}
