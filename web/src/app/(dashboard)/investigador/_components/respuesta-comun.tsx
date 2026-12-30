/** Lo que comparten las respuestas del Investigador: su titular y su estado sin nada que enseñar. */

import type { ReactNode } from "react";
import { PanelEmpty } from "@/components/console/panel";

/** Rotula la sección entera, que lo toma por su `id`. */
export const ID_TITULAR = "investigador-respuesta";

export function Titular({ children }: { children: ReactNode }) {
  return (
    <h2 id={ID_TITULAR} className="font-display text-tf-title font-semibold" aria-live="polite">
      {children}
    </h2>
  );
}

/** Quitar filtros es lo único que cambia un resultado vacío, y ya están a la vista en la caja. */
export function Vacio() {
  return <PanelEmpty title="No hay nada que enseñar" hint="Quita algún filtro, arriba, para ampliar la búsqueda." />;
}
