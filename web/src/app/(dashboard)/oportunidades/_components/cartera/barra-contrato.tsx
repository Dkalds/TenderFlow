import { Sitio } from "@/components/console/sitio";
import { cn } from "@/lib/utils";
import type { Barra, Eje } from "../../_lib/contratos";

/**
 * Un contrato en el eje: lo recorrido en verde hondo, lo que queda en verde claro
 * y, a trazos, cuándo se espera el nuevo concurso. Es dibujo: lo mismo va escrito
 * en su fila.
 */
export function BarraContrato({
  barra,
  eje,
  espera,
  terminado,
}: {
  barra: Barra;
  eje: Eje;
  /** El concurso se espera ya, o debería haber salido, y nadie lo ha preparado. */
  espera: boolean;
  terminado: boolean;
}) {
  const { desde, hasta, grosor, concurso } = barra;
  const corte = Math.min(hasta, Math.max(desde, eje.hoy));
  return (
    <>
      <Sitio x={`${desde}%`}>
        <svg
          aria-hidden="true"
          width={`${hasta - desde}%`}
          height={grosor}
          className="bg-rio-2 min-w-1 self-center overflow-hidden rounded-full"
        >
          {terminado ? null : (
            <rect
              x={`${hasta > desde ? ((corte - desde) / (hasta - desde)) * 100 : 0}%`}
              width="100%"
              height="100%"
              className="fill-orilla"
            />
          )}
        </svg>
      </Sitio>
      {concurso ? (
        <Sitio x={`${concurso.desde}%`} className="py-1">
          <svg
            aria-hidden="true"
            width={`${concurso.hasta - concurso.desde}%`}
            className={cn(
              "h-full rounded-md border border-dashed",
              // El velo del marco la deja ver también encima de una barra gruesa.
              espera ? "border-sol bg-sol/20" : "border-orilla bg-rail/35",
            )}
          />
        </Sitio>
      ) : null}
    </>
  );
}

/** La raya de hoy, de arriba abajo del eje. */
export function RayaHoy({ x }: { x: number }) {
  return (
    <Sitio x={`${x}%`}>
      <span aria-hidden="true" className="relative">
        <span className="bg-sol absolute inset-y-0 w-0.5 -translate-x-1/2 rounded-full" />
        <span className="bg-sol text-sol-foreground text-tf-meta absolute top-0 -translate-x-1/2 rounded-md px-2 py-0.5 font-semibold">
          Hoy
        </span>
      </span>
    </Sitio>
  );
}

export function LeyendaContratos({ className }: { className?: string }) {
  return (
    <ul className={cn("text-tf-meta flex flex-wrap gap-x-5 gap-y-2", className)}>
      <li className="flex items-center gap-2">
        <span aria-hidden="true" className="bg-orilla h-2 w-6 rounded-full" />
        Más grueso, más importe
      </li>
      <li className="flex items-center gap-2">
        <span aria-hidden="true" className="border-orilla h-4 w-6 rounded-sm border border-dashed" />
        Cuándo esperamos el nuevo concurso (estimado)
      </li>
    </ul>
  );
}
