import { cn } from "@/lib/utils";
import { curvasEntre, deformeDe, type Isla, mancha } from "../../_lib/isla";
import { TONO_ALTURA } from "../../_lib/personas";

/** Las curvas de entre una altura y la siguiente, un punto más claras que el suelo que pisan. */
const TRAZO_CURVA = ["stroke-cumbre-media/35", "stroke-cumbre-media/50", "stroke-cumbre-cima/45"];

/**
 * La isla sin nadie: el agua, las cuatro alturas y sus curvas. Se estira a lo ancho y
 * no a lo alto, como los sitios de encima. Lo que dice está en la lista de personas.
 */
export function IslaDibujo({ isla, sobre }: { isla: Isla; sobre?: number | null }) {
  const playa = isla.alturas[0];
  return (
    <svg
      aria-hidden="true"
      viewBox={`0 0 ${isla.ancho} ${isla.alto}`}
      preserveAspectRatio="none"
      className="pointer-events-none absolute inset-0 size-full overflow-visible"
    >
      {isla.oleaje.map((separacion) => (
        <path
          key={separacion}
          d={mancha({ ...playa, rx: playa.rx + separacion, ry: playa.ry + separacion }, deformeDe(0))}
          fill="none"
          vectorEffect="non-scaling-stroke"
          strokeWidth={1.5}
          className="stroke-cumbre-oferta"
        />
      ))}
      {isla.alturas.map((altura, i) => (
        <g key={TONO_ALTURA[i].relleno}>
          <path
            d={mancha(altura, deformeDe(i))}
            vectorEffect="non-scaling-stroke"
            strokeWidth={3}
            className={cn(TONO_ALTURA[i].relleno, sobre === i ? "stroke-sol" : "stroke-transparent")}
          />
          {i < isla.alturas.length - 1
            ? curvasEntre(isla, i).map((curva) => (
                <path
                  key={curva}
                  d={curva}
                  fill="none"
                  vectorEffect="non-scaling-stroke"
                  strokeWidth={1.2}
                  className={TRAZO_CURVA[i]}
                />
              ))
            : null}
        </g>
      ))}
    </svg>
  );
}

export function Bandera({ className }: { className?: string }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 30 36" className={className}>
      <path d="M4 5c7-4 11 4 22 0v16c-11 4-15-4-22 0z" strokeWidth={2.5} className="fill-sol stroke-rail" />
      <path d="M4 3v31" strokeWidth={3} strokeLinecap="round" className="stroke-rail" />
    </svg>
  );
}
