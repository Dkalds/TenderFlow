import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * Cabecera de columna de tabla: el único rótulo de la consola que va en
 * versal. Sans, 12 px, seminegrita, con un tracking corto (0,04em) que abre la
 * versal lo justo. Es `TableHead`, y lo usan también las tablas hechas a mano
 * (`Th`) y las cabeceras de lista que imitan una
 * tabla. Si la cabecera es un `<button>` (ordenable), la clase va en el botón:
 * el navegador pone `text-transform: none` a los botones y no la heredan.
 */
export const CABECERA_COLUMNA = "text-tf-micro font-semibold uppercase tracking-[0.04em] text-muted-foreground";

/**
 * Una tabla que no cabe tiene que poder desplazarse con el teclado (WCAG 2.1.1).
 * Solo si desborda: en las demás sería una parada de Tab que no hace nada. Es una
 * `ref` y no un hook porque una página de servidor importa de este fichero.
 */
function enfocableSiDesborda(caja: HTMLDivElement) {
  const tabla = caja.querySelector("table");
  const medir = () => {
    if (caja.scrollWidth <= caja.clientWidth) {
      for (const atributo of ["tabindex", "role", "aria-label"]) caja.removeAttribute(atributo);
      return;
    }
    caja.tabIndex = 0;
    caja.setAttribute("role", "region");
    caja.setAttribute(
      "aria-label",
      tabla?.getAttribute("aria-label") || tabla?.caption?.textContent || "Tabla con desplazamiento horizontal",
    );
  };
  medir();
  if (typeof ResizeObserver === "undefined") return;
  const observador = new ResizeObserver(medir);
  observador.observe(caja);
  if (tabla) observador.observe(tabla);
  return () => observador.disconnect();
}

function Table({ className, ...props }: React.ComponentProps<"table">) {
  return (
    <div ref={enfocableSiDesborda} className="relative w-full overflow-auto focus-visible:-outline-offset-2">
      <table className={cn("text-tf-body w-full caption-bottom", className)} {...props} />
    </div>
  );
}

function TableHeader({ className, ...props }: React.ComponentProps<"thead">) {
  return <thead className={cn("[&_tr]:border-b", className)} {...props} />;
}

function TableBody({ className, ...props }: React.ComponentProps<"tbody">) {
  return <tbody className={cn("[&_tr:last-child]:border-0", className)} {...props} />;
}

function TableRow({ className, ...props }: React.ComponentProps<"tr">) {
  return (
    <tr
      className={cn(
        // Tintes de la escala: /5 al pasar, /10 la fila seleccionada. 110 ms,
        // solo color: una fila se cruza con el ratón decenas de veces por minuto
        // (docs/frontend-motion.md).
        "border-divider-subtle hover:bg-primary-hover data-[state=selected]:bg-primary-selected border-b transition-colors duration-110",
        className,
      )}
      {...props}
    />
  );
}

/** `<th>` de columna de las tablas hechas a mano: el rótulo, sin el alto ni el relleno de `TableHead`. */
function Th({ className, ...props }: React.ComponentProps<"th">) {
  return <th scope="col" className={cn(CABECERA_COLUMNA, className)} {...props} />;
}

function TableHead({ className, ...props }: React.ComponentProps<"th">) {
  return (
    <th
      data-slot="table-head"
      className={cn(
        "h-8 px-2 text-left align-middle [&:has([role=checkbox])]:pr-0 [&>[role=checkbox]]:translate-y-[2px]",
        CABECERA_COLUMNA,
        className,
      )}
      {...props}
    />
  );
}

function TableCell({
  className,
  numeric,
  ...props
}: React.ComponentProps<"td"> & {
  /** Columna de cifras: alineada a la derecha (las cifras ya son tabulares). */
  numeric?: boolean;
}) {
  return (
    <td
      data-slot="table-cell"
      className={cn(
        // Cifras siempre tabulares: sin `tnum` las columnas de importe bailan al
        // cambiar de página y se pierde la comparación vertical, que es para lo
        // que existe una tabla.
        "px-2 py-1.5 align-middle tabular-nums [&:has([role=checkbox])]:pr-0 [&>[role=checkbox]]:translate-y-[2px]",
        numeric && "text-right",
        className,
      )}
      {...props}
    />
  );
}

function TableCaption({ className, ...props }: React.ComponentProps<"caption">) {
  return <caption className={cn("text-tf-meta text-muted-foreground mt-4", className)} {...props} />;
}

export { Table, TableHeader, TableBody, TableHead, TableRow, TableCell, TableCaption, Th };
