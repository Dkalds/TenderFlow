import type { ReactNode } from "react";

/**
 * La cabecera de una vista de Mercado: primero la conclusión, a la derecha los
 * mandos. Es un `h2`: el `h1` de la pantalla lo pinta `SpaceShell`.
 *
 * El titular es un dato de la API dicho en una frase, no un rótulo. Mientras
 * falte la cifra —cargando, ámbito vacío, serie corta— se queda en `pregunta`:
 * un titular con un guion o un cero de relleno afirmaría algo que no se sabe.
 */
export function TitularVista({
  titular,
  pregunta,
  detalle,
  children,
}: {
  titular: ReactNode | null;
  pregunta: string;
  detalle?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3 pt-1 pb-1">
      <div className="min-w-0">
        <h2 className="font-display text-tf-title max-w-[60ch] font-semibold text-balance">{titular ?? pregunta}</h2>
        {detalle ? <p className="text-tf-body text-muted-foreground mt-1 max-w-[75ch]">{detalle}</p> : null}
      </div>
      {children ? <div className="flex flex-wrap items-center gap-2">{children}</div> : null}
    </div>
  );
}

/** La cifra del titular, en el único acento de la frase. */
export function Dato({ children }: { children: ReactNode }) {
  return <span className="tf-tnum text-primary">{children}</span>;
}
