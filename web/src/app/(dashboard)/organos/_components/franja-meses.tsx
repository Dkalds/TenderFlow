import { cn, formatDate, formatMonth } from "@/lib/utils";

import { enLaLinea, meses } from "../_lib/meses";

const ALTO = 34;

/** Los nombres de los meses, uno de cada dos, a plomo con las franjas de debajo. */
export function EjeMeses() {
  return (
    <>
      <span className="sr-only">Próximos 12 meses</span>
      <svg aria-hidden="true" width="100%" height="15" className="block overflow-visible normal-case">
        {meses()
          .filter((_, i) => i % 2 === 0)
          .map(({ clave, x }) => (
            <text key={clave} x={`${x}%`} y="12" className="fill-muted-foreground font-medium tracking-normal">
              {formatMonth(clave)}
            </text>
          ))}
      </svg>
    </>
  );
}

/**
 * Los doce meses de un cliente en una línea: un punto por cada día en que cierra un plazo
 * y una raya por cada día en que vence un contrato. Las coordenadas van en porcentaje,
 * como en la ficha, para que el punto siga redondo a cualquier ancho.
 */
export function FranjaMeses({
  plazos,
  fechasFin,
  className,
}: {
  /** Días en orden, de lo más próximo a lo más lejano. */
  plazos: readonly string[];
  fechasFin: readonly string[];
  className?: string;
}) {
  const voz = [
    plazos.length > 0 && `Próximo cierre, ${formatDate(plazos[0])}`,
    fechasFin.length > 0 && `${plazos.length > 0 ? "próximo" : "Próximo"} vencimiento, ${formatDate(fechasFin[0])}`,
  ].filter(Boolean);
  return (
    <svg
      role="img"
      aria-label={voz.join("; ") || "Nada cierra ni vence en los próximos 12 meses"}
      width="100%"
      height={ALTO}
      className={cn("block overflow-visible", className)}
    >
      {meses().map(({ clave, x }) => (
        <line key={clave} x1={`${x}%`} x2={`${x}%`} y1="0" y2={ALTO} className="stroke-divider-subtle" />
      ))}
      <line x1="0" x2="100%" y1={ALTO - 0.5} y2={ALTO - 0.5} className="stroke-border" />
      {fechasFin.map((dia) => (
        <line
          key={dia}
          x1={`${enLaLinea(dia)}%`}
          x2={`${enLaLinea(dia)}%`}
          y1="14"
          y2={ALTO - 1}
          strokeWidth="2"
          className="stroke-foreground/70"
        />
      ))}
      {plazos.map((dia) => (
        <circle key={dia} cx={`${enLaLinea(dia)}%`} cy="6" r="4.5" className="fill-primary" />
      ))}
    </svg>
  );
}

/** Qué es cada marca, debajo de la lista. */
export function LeyendaFranja() {
  return (
    <>
      <span className="inline-flex items-center gap-1.5">
        <svg aria-hidden="true" viewBox="0 0 10 10" className="size-2.5">
          <circle cx="5" cy="5" r="4.5" className="fill-primary" />
        </svg>
        Cierra un plazo
      </span>
      <span className="inline-flex items-center gap-1.5">
        <svg aria-hidden="true" viewBox="0 0 6 14" className="h-3.5 w-1.5">
          <line x1="3" x2="3" y1="0" y2="14" strokeWidth="2" className="stroke-foreground/70" />
        </svg>
        <span>
          Vence un contrato<span className="md:hidden"> en los próximos 12 meses</span>
        </span>
      </span>
    </>
  );
}
