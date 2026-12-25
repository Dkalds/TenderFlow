/**
 * F1.6 — los chips de las etiquetas de organización, solo lectura.
 *
 * Separados de `etiquetas-objeto.tsx` porque quien solo los pinta (la tarjeta
 * del tablero de oportunidades) no debe cargar el editor con su popover y su
 * formulario: un módulo entra entero en el bundle.
 *
 * El color va en un punto junto al nombre y no en el texto ni en el fondo: el
 * nombre se lee siempre con el contraste del tema, elija el equipo el color
 * que elija.
 */
import { Badge } from "@/components/ui/badge";
import type { EtiquetaAplicada } from "@/hooks/use-etiquetas";
import { cn } from "@/lib/utils";

export function EtiquetaChip({ etiqueta }: { etiqueta: Pick<EtiquetaAplicada, "nombre" | "color"> }) {
  return (
    // El `Badge` de contorno de la consola; el punto de color va a 6 px, no a
    // los 12 de un icono de chip.
    <Badge variant="outline" size="sm" className="max-w-[14rem] bg-background [&_svg]:size-1.5">
      {/* `fill` es un atributo de presentación SVG, no un estilo inline: la CSP
          (`style-src`, C2.8) no lo gobierna y el color sigue viniendo del dato. */}
      <svg aria-hidden="true" viewBox="0 0 6 6">
        <circle cx="3" cy="3" r="3" fill={etiqueta.color} />
      </svg>
      <span className="truncate">{etiqueta.nombre}</span>
    </Badge>
  );
}

export function EtiquetaChips({
  etiquetas,
  className,
}: {
  etiquetas: readonly EtiquetaAplicada[] | undefined;
  className?: string;
}) {
  if (!etiquetas?.length) return null;
  return (
    <ul aria-label="Etiquetas" className={cn("flex flex-wrap gap-1", className)}>
      {etiquetas.map((etiqueta) => (
        <li key={etiqueta.id}>
          <EtiquetaChip etiqueta={etiqueta} />
        </li>
      ))}
    </ul>
  );
}
