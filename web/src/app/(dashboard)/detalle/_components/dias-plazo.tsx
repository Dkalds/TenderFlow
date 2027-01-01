import { type PlazoVisual, tonoPlazo } from "@/components/pursuits/pursuit-presenters";
import { cn } from "@/lib/utils";

/** El último día manda la hora, si se publicó: a las 18:00 no da igual que cierre a las 13:00 o a las 23:59. */
function elMismoDia({ banda, hora, texto }: PlazoVisual): string {
  if (!hora) return texto;
  return banda === "pasado" ? `Cerró a las ${hora}` : `Hoy, ${hora}`;
}

/** Los días que quedan. Junto a la fecha en una línea (`corto` y la tarjeta del móvil), la frase entera no cabe. */
export function DiasPlazo({ plazo, corto, className }: { plazo: PlazoVisual; corto: boolean; className?: string }) {
  return (
    <span className={cn("text-tf-meta font-medium", tonoPlazo(plazo, "text-muted-foreground"), className)}>
      {plazo.banda !== "pasado" && plazo.dias > 0 ? (
        <>
          {plazo.dias} d
          <span className={corto ? "sr-only" : "max-md:sr-only"}>
            {plazo.hora ? `, a las ${plazo.hora}` : " para cierre"}
          </span>
        </>
      ) : plazo.dias === 0 ? (
        elMismoDia(plazo)
      ) : (
        plazo.texto
      )}
    </span>
  );
}
