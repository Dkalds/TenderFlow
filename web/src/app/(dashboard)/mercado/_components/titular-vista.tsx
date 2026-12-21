import type { ReactNode } from "react";

/**
 * La cabecera de una vista de Mercado: primero la conclusión, a la derecha los
 * mandos.
 *
 * El titular es un dato de la API dicho en una frase, no un rótulo. Mientras
 * falte la cifra —cargando, ámbito vacío, serie corta— se queda en `pregunta`:
 * un titular con un guion o un cero de relleno afirmaría algo que no se sabe.
 */
export function TitularVista({
  nombre,
  titular,
  pregunta,
  detalle,
  children,
}: {
  /** El `h1` de la vista, solo para lector de pantalla: la pestaña ya lo dice. */
  nombre: string;
  titular: ReactNode | null;
  pregunta: string;
  detalle?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="min-w-0">
        <h1 className="sr-only">{nombre}</h1>
        <h2 className="font-display text-tf-title font-semibold text-balance">{titular ?? pregunta}</h2>
        {detalle ? <p className="mt-1 text-tf-meta text-muted-foreground">{detalle}</p> : null}
      </div>
      {children ? <div className="flex flex-wrap items-center gap-2">{children}</div> : null}
    </div>
  );
}

/** La cifra del titular, en el único acento de la frase. */
export function Dato({ children }: { children: ReactNode }) {
  return <span className="tf-tnum text-primary">{children}</span>;
}
