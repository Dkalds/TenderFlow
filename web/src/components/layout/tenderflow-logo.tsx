import { cn } from "@/lib/utils";
import { MARCA_NOMBRE, TF_MARK_ESCALA, TF_MARK_PATHS, TF_MARK_STROKE, TF_MARK_VIEWBOX } from "@/lib/marca";

/**
 * Lado de la caja de la marca por tamaño, como clase literal y no como `style`:
 * el logo se pinta en el HTML del servidor y una CSP sin `'unsafe-inline'`
 * bloquea ese atributo (C2.8). Un tamaño nuevo es una fila aquí.
 */
const LADO_CAJA = {
  26: "size-[26px]",
  28: "size-[28px]",
  30: "size-[30px]",
  32: "size-[32px]",
} as const;

/**
 * Monograma TF en trazo. Toma el color de `currentColor`, así que quien lo
 * monta decide sobre qué fondo va. El trazo sale de `lib/marca.ts`, la única
 * copia que comparten el logo, el rail y las imágenes OG.
 */
function TFMark({ size = 24, className }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox={TF_MARK_VIEWBOX}
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeWidth={TF_MARK_STROKE}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {TF_MARK_PATHS.map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  );
}

interface TenderFlowLogoProps {
  /** Muestra u oculta el wordmark junto a la marca. */
  showText?: boolean;
  /** Lado de la caja de la marca, en px. */
  boxSize?: keyof typeof LADO_CAJA;
  /** Sobre el marco verde (`--rail`): la caja va en claro, o el verde de la marca se pierde en el del fondo. */
  sobreMarco?: boolean;
  className?: string;
}

/**
 * Marca + wordmark. La caja es plana: sin el halo de color que la rodeaba
 * (el resplandor de «app icon» de las plantillas) y sin sombra. El wordmark va
 * en `font-display` a 15 px, el mínimo al que la regla de la casa permite la
 * display; la línea de sector, en sans a 11 px y en frase.
 */
export function TenderFlowLogo({ showText = true, boxSize = 32, sobreMarco = false, className }: TenderFlowLogoProps) {
  const iconSize = Math.round(boxSize * TF_MARK_ESCALA);

  return (
    <span className={cn("flex items-center gap-2", className)}>
      <span
        // `rounded-md` (8 px) en todos los tamaños: era el radio a 30 y 32 px; a
        // 26 y 28 eran 7 px, fuera de la escala de radios de la casa.
        className={cn(
          "grid shrink-0 place-items-center rounded-md",
          sobreMarco ? "bg-rail-foreground text-rail" : "bg-primary text-primary-foreground",
          LADO_CAJA[boxSize],
        )}
      >
        <TFMark size={iconSize} />
      </span>

      {showText && (
        <span className="min-w-0">
          <span className="font-display text-tf-lede block truncate font-semibold">{MARCA_NOMBRE}</span>
          <span
            className={cn(
              "text-tf-micro block truncate font-medium",
              sobreMarco ? "text-rail-muted" : "text-muted-foreground",
            )}
          >
            Sector público
          </span>
        </span>
      )}
    </span>
  );
}
