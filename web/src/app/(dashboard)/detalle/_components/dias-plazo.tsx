import { type PlazoVisual, tonoPlazo } from "@/components/pursuits/pursuit-presenters";
import { cn } from "@/lib/utils";

/**
 * Los días que quedan. Junto a la fecha en una línea (`corto` y la tarjeta del móvil), la frase entera no cabe.
 *
 * Va aparte de `detalle-celdas` porque también la pinta Resumen, que no carga lo demás de aquella tabla.
 */
export function DiasPlazo({ plazo, corto, className }: { plazo: PlazoVisual; corto: boolean; className?: string }) {
  return (
    <span className={cn("text-tf-meta font-medium", tonoPlazo(plazo, "text-muted-foreground"), className)}>
      {plazo.banda !== "pasado" && plazo.dias > 0 ? (
        <>
          {plazo.dias} d<span className={corto ? "sr-only" : "max-md:sr-only"}> para cierre</span>
        </>
      ) : (
        plazo.texto
      )}
    </span>
  );
}
