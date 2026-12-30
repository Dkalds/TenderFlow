import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * La puntuación de una licitación pintada como altitud: la firma del producto.
 * Cuanto más alta la banda, más cálido y saturado el tono, como en las tintas
 * hipsométricas de un mapa físico (tokens `--cota-*` de `globals.css`). Dos
 * piezas y una sola tabla de color: `CotaScore`, la cifra en su cota, y
 * `ChipBanda`, el nombre de la banda.
 *
 * El color no va solo: la cifra o la palabra dicen lo mismo. El contraste de
 * cada par lo mide `contraste-tokens.test.ts` en los dos temas.
 *
 * Solo pintan lo que da la API (ADR-014).
 */

/* Cadenas completas y estáticas: el JIT de Tailwind solo ve lo que está escrito. */
const CLASE_BANDA = {
  Caliente: "bg-cota-hot text-cota-hot-foreground",
  Atractiva: "bg-cota-warm text-cota-warm-foreground",
  Tibia: "bg-cota-cold text-cota-cold-foreground",
  Descarte: "bg-cota-skip text-cota-skip-foreground",
} as const;

export type BandaPuntuacion = keyof typeof CLASE_BANDA;

/** ¿Es `valor` una de las cuatro bandas que devuelve la API? */
export function esBandaConocida(valor: string | null | undefined): valor is BandaPuntuacion {
  return valor != null && Object.prototype.hasOwnProperty.call(CLASE_BANDA, valor);
}

function claseBanda(banda: string | null | undefined): string {
  return esBandaConocida(banda) ? CLASE_BANDA[banda] : CLASE_BANDA.Descarte;
}

export interface ChipBandaProps extends React.HTMLAttributes<HTMLSpanElement> {
  /** La banda tal como la da la API. Sin banda, «Sin puntuar». */
  banda: string | null | undefined;
  /** `sm` (20 px, filas y tablas) o `md` (22 px, cabeceras de ficha). */
  size?: "sm" | "md";
}

export function ChipBanda({ banda, size = "sm", className, ...props }: ChipBandaProps) {
  return (
    <span
      data-slot="chip-banda"
      {...props}
      className={cn(
        "inline-flex items-center rounded-md font-semibold whitespace-nowrap",
        size === "md" ? "text-tf-meta h-5.5 px-2" : "text-tf-micro h-5 px-1.5",
        claseBanda(banda),
        className,
      )}
    >
      {banda || "Sin puntuar"}
    </span>
  );
}

const TALLA_COTA = {
  /** Filas de tabla y listas. */
  sm: "h-6 min-w-9 px-1.5 text-tf-body",
  /** Filas del Radar y tarjetas. */
  md: "h-9 min-w-12 px-2 text-tf-title",
  /** Cabecera de una ficha o de un inspector. */
  lg: "h-14 min-w-18 px-3 text-tf-hero",
} as const;

/** La cifra de la puntuación sobre su cota. Sin puntuar, una raya sobre la cota baja. */
export function CotaScore({
  score,
  banda,
  size = "sm",
  className,
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & {
  score: number | null | undefined;
  banda: string | null | undefined;
  size?: keyof typeof TALLA_COTA;
}) {
  return (
    <span
      data-slot="cota-score"
      {...props}
      className={cn(
        "font-display tf-tnum inline-flex flex-none items-center justify-center rounded-md leading-none font-semibold",
        TALLA_COTA[size],
        claseBanda(banda),
        className,
      )}
    >
      {score == null ? "—" : Math.round(score)}
    </span>
  );
}
