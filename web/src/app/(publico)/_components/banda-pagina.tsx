import type { ReactNode } from "react";
import { cn, formatNumber } from "@/lib/utils";

/**
 * Cabecera de las páginas públicas que no son la portada: la misma banda pino,
 * con el titular a la izquierda y, si la página lo tiene, su dibujo o su total a
 * la derecha. El contenido va en una hoja que monta sobre ella (`HOJA_BANDA`).
 *
 * `dark` fijo en los dos temas, como en el hero: es lo que da a la banda las
 * tintas medidas para fondo oscuro.
 */
export function BandaPagina({
  titulo,
  antes,
  children,
  lado,
  conHoja = true,
}: {
  titulo: string;
  /** Lo que va sobre el titular: las migas de pan. */
  antes?: ReactNode;
  /** La entrada, bajo el titular. */
  children?: ReactNode;
  lado?: ReactNode;
  /** Si el contenido monta sobre la banda, que entonces deja sitio abajo. */
  conHoja?: boolean;
}) {
  return (
    <div className="dark bg-rail text-foreground overflow-hidden">
      <div
        className={cn(
          "mx-auto grid w-full max-w-6xl grid-cols-1 items-center gap-x-14 gap-y-10 px-6 pt-10 md:pt-14",
          conHoja ? "pb-24 md:pb-28" : "pb-12 md:pb-16",
          lado != null && "lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]",
        )}
      >
        <div className="min-w-0">
          {antes}
          <h1
            className={cn(
              "font-display font-semibold text-balance [overflow-wrap:break-word]",
              // El objeto de un contrato puede pasar de 200 caracteres: a tamaño de titular llenaría la pantalla.
              titulo.length > 70
                ? "max-w-[44ch] text-2xl leading-[1.15] tracking-[-0.02em] md:text-3xl"
                : "max-w-[24ch] text-3xl leading-[1.06] tracking-[-0.03em] sm:text-4xl md:text-5xl",
            )}
          >
            {titulo}
          </h1>
          {children}
        </div>
        {lado}
      </div>
    </div>
  );
}

/* La hoja que monta sobre la banda y lleva el contenido de la página. */
export const HOJA_BANDA = "border-divider bg-card relative -mt-12 rounded-xl border px-5 py-3 sm:px-8 sm:py-5";

/**
 * Párrafo de entrada, bajo el titular de la banda. `52ch` son unas 75 letras por línea: el `ch` mide el
 * cero, más ancho que la letra media. Es la medida de todo el texto corrido de la superficie pública.
 */
export function EntradaBanda({ children }: { children: ReactNode }) {
  return (
    <p className="text-foreground/85 mt-6 max-w-[52ch] text-base leading-relaxed text-pretty md:text-lg">{children}</p>
  );
}

/**
 * Los anuncios de un hub: en grande los que admiten ofertas y detrás el total,
 * dicho siempre como «contando las ya cerradas». Si no se sabe cuántos siguen en
 * plazo (`null`), la cifra grande es el total.
 */
export function TotalBanda({ total, enPlazo }: { total: number; enPlazo: number | null }) {
  return (
    <p className="mt-8 flex items-baseline gap-3">
      <span className="font-display tf-tnum text-5xl leading-none font-semibold tracking-[-0.03em] md:text-6xl">
        {formatNumber(enPlazo ?? total)}
      </span>{" "}
      <span className="text-muted-foreground text-base">
        {enPlazo != null && `en plazo${enPlazo < total ? ` · ${formatNumber(total)} ` : ""}`}
        {enPlazo !== total && "en total, contando las ya cerradas"}
      </span>
    </p>
  );
}
