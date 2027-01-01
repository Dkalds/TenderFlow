"use client";

/** Lo que va sobre la banda oscura y usan la caja y las respuestas. Aparte, para que la primera carga no traiga más. */

import { useId, type ComponentProps, type ReactNode } from "react";
import { X } from "lucide-react";
import { MARCO } from "@/components/layout/marco";
import { cn, formatNumber } from "@/lib/utils";

/**
 * El aire a los lados, igual en la caja, la banda y el papel. A la derecha, con el asistente abierto
 * en pantalla ancha, el hueco que le deja la página (`--hueco`).
 */
export const LADOS = "px-4 md:px-7 xl:pr-[var(--hueco,1.75rem)]";
/** El panel del asistente mide 32rem (`sm:max-w-lg`), con su margen. */
export const HUECO_ASISTENTE = "xl:[--hueco:34rem]";

/** Mientras llega otra respuesta, la de antes sigue a la vista y más tenue; el fondo de la banda, no. */
export const ATENUADO = "transition-opacity group-aria-busy/respuesta:opacity-60";
/** Lo mismo para una pieza suelta que espera lo suyo, con su propio `aria-busy`. */
export const ATENUADO_SOLO = "transition-opacity aria-busy:opacity-60";

/** La banda sigue a la caja sin costura: con altos fraccionarios asomaba el papel entre las dos. */
export function Banda({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cn(MARCO, LADOS, "-mt-px overflow-x-clip pt-4 pb-5", className)}>
      <div className={ATENUADO}>{children}</div>
    </div>
  );
}

export const ENLACE_BANDA =
  "text-tf-body text-rail-foreground decoration-rail-muted hover:decoration-rail-foreground focus-visible:ring-sol inline-flex min-h-8 cursor-pointer items-center rounded-sm text-left underline underline-offset-4 focus-visible:ring-2 focus-visible:outline-none disabled:cursor-default disabled:opacity-60 max-md:min-h-11";

/** Una salida que no es la principal: subrayada, sin caja. */
export function EnlaceBanda({ className, ...boton }: ComponentProps<"button">) {
  return <button type="button" className={cn(ENLACE_BANDA, className)} {...boton} />;
}

/** En el móvil, una fila que se desplaza de lado a lado de la pantalla; en ancho, baja de línea. */
export const FILA_DESLIZANTE =
  "relative flex min-w-0 [scrollbar-width:none] items-center max-md:-mx-4 max-md:overflow-x-auto max-md:px-4 md:flex-wrap [&::-webkit-scrollbar]:hidden";

/** Los filtros de la frase, en una fila que en el móvil se desplaza. A la derecha, sus salidas. */
export function FilaFiltros({
  rotulo,
  chips,
  salidas,
  children,
}: {
  rotulo: string;
  chips: ReactNode;
  salidas: ReactNode;
  /** Lo que va tras los filtros, en la misma fila. */
  children?: ReactNode;
}) {
  return (
    <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
      <div className={cn(FILA_DESLIZANTE, "gap-2 max-md:basis-[calc(100%+2rem)]")}>
        <span className="text-tf-body text-rail-muted flex-none max-md:sr-only">{rotulo}</span>
        {chips}
      </div>
      {children}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1 max-md:grow max-md:justify-between md:ml-auto [&>:only-child]:ml-auto">
        {salidas}
      </div>
    </div>
  );
}

/** Un filtro leído en la frase, con cuántos contratos quedan al ponerlo. Pulsarlo lo quita. */
export function ChipBanda({
  texto,
  quedan = null,
  onQuitar,
}: {
  texto: string;
  quedan?: number | null;
  onQuitar: () => void;
}) {
  const id = useId();
  return (
    <button
      type="button"
      onClick={onQuitar}
      aria-label={`Quitar el filtro «${texto.replace(/\u00a0/g, " ")}»`}
      aria-describedby={quedan === null ? undefined : id}
      className="border-rail-line hover:bg-rail-hover text-tf-body focus-visible:ring-sol inline-flex h-9 max-w-full cursor-pointer items-center gap-2 rounded-md border px-3 font-medium transition-colors focus-visible:ring-2 focus-visible:outline-none max-md:h-11 max-md:flex-none"
    >
      <span className="truncate">{texto}</span>
      {quedan !== null && (
        <span
          id={id}
          className={cn("font-display text-tf-lede tf-tnum font-semibold", quedan === 0 ? "text-sol" : "text-orilla")}
        >
          <span className="sr-only">Quedan </span>
          {formatNumber(quedan)}
        </span>
      )}
      <X aria-hidden="true" className="text-rail-muted size-3.5 flex-none" />
    </button>
  );
}
