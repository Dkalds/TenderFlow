"use client";

import Link from "next/link";
import { PanelEmpty } from "@/components/console/panel";
import { Button } from "@/components/ui/button";

const enlaceWatchlist = (
  <Link href="/mi-watchlist" className="text-primary font-medium hover:underline">
    Mi Watchlist
  </Link>
);

/** «De mis alertas» puesto: qué reglas lo alimentan y cómo quitarlo. */
export interface VacioDeAlertas {
  reglasActivas: number | null | undefined;
  onQuitar: () => void;
}

/**
 * La bandeja vacía, diciendo qué hacer (C7.3). Con «De mis alertas» hay dos
 * vacíos que no son el mismo: no tener ninguna regla activa y haberlo revisado
 * todo.
 */
export function RadarVacio({ alertas }: { alertas?: VacioDeAlertas }) {
  if (!alertas) {
    return (
      <PanelEmpty
        size="pagina"
        className="md:px-3.5"
        title="Bandeja al día"
        hint={
          <>
            No quedan señales con el ámbito actual. Si has acotado la tecnología en la barra de ámbito, quítala para ver
            el resto. Para enterarte de lo que se publique sin volver aquí, crea una regla en {enlaceWatchlist}.
          </>
        }
      />
    );
  }
  const sinReglas = alertas.reglasActivas === 0;
  return (
    <PanelEmpty
      size="pagina"
      className="md:px-3.5"
      title={sinReglas ? "No tienes ninguna regla activa" : "Nada por revisar de tus alertas"}
      hint={
        sinReglas ? (
          <>Crea o reactiva una regla en {enlaceWatchlist} y lo que encuentre se revisará aquí.</>
        ) : (
          <>
            Aquí entra lo que encuentran tus reglas mientras está abierto y en plazo, hasta que lo sigues, lo descartas
            o abres su oportunidad. Si has acotado la tecnología o dejado solo las elegibles, puede haber más. Lo que
            aún no tiene fecha límite está en {enlaceWatchlist}.
          </>
        )
      }
      action={
        <Button type="button" variant="outline" size="sm" onClick={alertas.onQuitar}>
          Ver todo el Radar
        </Button>
      }
    />
  );
}
