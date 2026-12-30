import { cn } from "@/lib/utils";
import { MARCA_NOMBRE, MARCA_SIMBOLO, MARCA_VIEWBOX } from "@/lib/marca";

/**
 * Lado del símbolo por tamaño, como clase literal y no como `style`: el logo se
 * pinta en el HTML del servidor y una CSP sin `'unsafe-inline'` bloquea ese
 * atributo (C2.8). Un tamaño nuevo es una fila aquí.
 */
const LADO = {
  26: "size-[26px]",
  28: "size-[28px]",
  30: "size-[30px]",
  32: "size-[32px]",
} as const;

interface TenderFlowLogoProps {
  /** Muestra u oculta el wordmark junto a la marca. */
  showText?: boolean;
  /** Lado del símbolo, en px. */
  boxSize?: keyof typeof LADO;
  /** Sobre el marco verde (`--rail`): el símbolo y los textos van en los claros del marco. */
  sobreMarco?: boolean;
  className?: string;
}

/**
 * Símbolo + wordmark. El símbolo va suelto, sin caja, halo ni sombra: ya es
 * su propia forma. El wordmark va en `font-display` a 16 px, el mínimo al que
 * la regla de la casa permite la display; la línea de sector, en sans a 12 px y
 * en frase.
 */
export function TenderFlowLogo({ showText = true, boxSize = 32, sobreMarco = false, className }: TenderFlowLogoProps) {
  return (
    <span className={cn("flex items-center gap-2", className)}>
      {/* El dibujo sale de `lib/marca.ts`, la única copia que comparten el logo, el rail y las imágenes OG. */}
      <svg
        viewBox={MARCA_VIEWBOX}
        aria-hidden="true"
        className={cn("shrink-0", sobreMarco ? "text-rail-foreground" : "text-foreground", LADO[boxSize])}
      >
        <path d={MARCA_SIMBOLO} fill="currentColor" />
      </svg>

      {showText && (
        <span className="min-w-0">
          <span className="font-display text-tf-lede block truncate font-semibold">{MARCA_NOMBRE}</span>{" "}
          {/* El `aria-label` de un enlace que envuelva el logo lleva también esta línea (WCAG 2.5.3),
              y el espacio de arriba evita que se lea «OutveySector». */}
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
