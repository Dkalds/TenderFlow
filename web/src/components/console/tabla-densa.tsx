import type { ReactNode } from "react";

import { Th } from "@/components/ui/table";
import { cn } from "@/lib/utils";

/** Tabla de las fichas de Ops: cabecera entre dos filetes y scroll lateral propio. `children` son las filas. */
export function TablaDensa({
  rotulo,
  columnas,
  derecha = [],
  className,
  children,
}: {
  /** Qué lista, para el lector de pantalla. */
  rotulo: string;
  columnas: string[];
  /** Las columnas de cifras, alineadas a la derecha. */
  derecha?: string[];
  className: string;
  children: ReactNode;
}) {
  return (
    <div className="overflow-x-auto">
      <table className={cn("text-tf-body w-full text-left", className)}>
        <caption className="sr-only">{rotulo}</caption>
        <thead className="border-divider border-y">
          <tr>
            {columnas.map((columna) => (
              <Th key={columna} className={cn("px-3 py-2", derecha.includes(columna) && "text-right")}>
                {columna}
              </Th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}
