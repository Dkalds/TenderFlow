import { CONTORNOS_CCAA, VIEWBOX_ESPANA } from "@/components/charts/contornos-ccaa";
import { cn } from "@/lib/utils";

/* Las curvas del mar de un mapa físico, de fuera adentro. Cada una es el mismo
   contorno con el trazo más ancho; la opacidad va en el grupo para que los
   bordes entre comunidades no se sumen. */
const CURVAS = [150, 104, 64, 30];

/**
 * España con las curvas de nivel del mar, para las bandas pino: detrás del mapa
 * de datos (portada e índice), sola en el 404 raíz y con una comunidad encendida
 * en su página.
 *
 * Es dibujo: no lleva ningún valor, y por eso la tierra es de un solo tono. Solo
 * se monta desde servidor: los contornos pesan demasiado para el JavaScript de
 * una página.
 */
export function Costa({
  tierra = false,
  comunidad,
  className,
}: {
  tierra?: boolean;
  /** Nombre en el mapa (`nombreEnMapa`) de la comunidad que se enciende. */
  comunidad?: string;
  className?: string;
}) {
  const encendida = CONTORNOS_CCAA.find(({ nombre }) => nombre === comunidad);
  return (
    <svg viewBox={VIEWBOX_ESPANA} aria-hidden="true" className={cn("block h-auto w-full overflow-visible", className)}>
      <defs>
        <g id="costa">
          {CONTORNOS_CCAA.map(({ nombre, d }) => (
            <path key={nombre} d={d} />
          ))}
        </g>
      </defs>
      {CURVAS.map((ancho) => (
        <use
          key={ancho}
          href="#costa"
          opacity={0.05}
          strokeWidth={ancho}
          strokeLinejoin="round"
          className="stroke-primary fill-none"
        />
      ))}
      {/* La tierra tapa las curvas: los tintes del mapa de datos son translúcidos y se verían por debajo. */}
      <use href="#costa" strokeWidth={2.5} strokeLinejoin="round" className="fill-rail stroke-rail" />
      {tierra && (
        <use href="#costa" strokeWidth={2.5} strokeLinejoin="round" className="fill-primary-ramp-2 stroke-rail" />
      )}
      {encendida && (
        <path d={encendida.d} strokeWidth={2.5} strokeLinejoin="round" className="fill-primary stroke-rail" />
      )}
    </svg>
  );
}
