"use client";

import { EllipsisVertical } from "lucide-react";
import { Diferido } from "@/components/ui/carga-diferida";
import type { Pursuit } from "@/hooks/use-pursuits";
import type { FaseKey } from "../_lib/fases";

const cargarOpciones = () => import("./mover-menu-opciones").then((modulo) => modulo.MoverMenuOpciones);

/**
 * El botón del menú, provisional y real. Su nombre accesible incluye el título
 * de la oportunidad porque en una columna hay varios y «Mover de fase» repetido
 * ocho veces no dice cuál es cuál.
 */
export function BotonMover({ pursuit, ...props }: { pursuit: Pursuit } & React.ComponentProps<"button">) {
  const titulo = pursuit.tender_title ?? `Licitación ${pursuit.licitacion_id}`;
  return (
    <button
      type="button"
      aria-label={`Mover «${titulo}» de fase`}
      aria-haspopup="menu"
      aria-expanded={false}
      className="tf-pressable diana-tactil text-muted-foreground hover:text-foreground hover:bg-accent focus-visible:ring-ring grid h-6 w-6 flex-none place-items-center rounded-md focus-visible:ring-1"
      {...props}
    >
      <EllipsisVertical className="h-3.5 w-3.5" aria-hidden="true" />
    </button>
  );
}

/**
 * La vía de teclado para mover una tarjeta.
 *
 * Arrastrar y soltar es cómodo con ratón y no existe sin él: `dragstart` no lo
 * emite el teclado y un lector de pantalla no tiene forma de expresar «suelta
 * esto en la tercera columna». Sin este menú el tablero sería una pantalla que
 * sólo se puede usar apuntando, así que **no es opcional**: cada tarjeta
 * arrastrable lo lleva. Sus opciones traen Radix y llegan después de pintar.
 */
export function MoverMenu({ pursuit, onMover }: { pursuit: Pursuit; onMover: (destino: FaseKey) => void }) {
  return (
    <Diferido
      cargar={cargarOpciones}
      props={{ pursuit, onMover }}
      abreCon="pulsar"
      disparador={(eventos) => <BotonMover pursuit={pursuit} {...eventos} />}
    />
  );
}
