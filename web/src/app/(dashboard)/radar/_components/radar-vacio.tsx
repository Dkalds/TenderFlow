"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { EnlaceIr, PanelEmpty } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { useWithFilters } from "@/lib/filters";
import { formatNumber } from "@/lib/utils";

const enlaceWatchlist = (
  <Link href="/mi-watchlist" className="text-primary font-medium hover:underline">
    Mi Watchlist
  </Link>
);

const enlacePerfil = (
  <Link href="/mi-perfil" className="text-primary font-medium hover:underline">
    Mi perfil
  </Link>
);

const PUEDE_HABER_MAS = "Si has acotado la tecnología o dejado solo las elegibles, puede haber más.";

/** «De mis alertas», «Para ti» o los dos puestos: qué los alimenta y cómo quitarlos. */
export interface VacioConFiltro {
  alertas?: { reglasActivas: number | null | undefined };
  paraTi?: { terminos: number | null | undefined };
  onQuitar: () => void;
}

/** Sin reglas o sin perfil, el filtro no puede traer nada: es otro vacío que haberlo revisado todo. */
function textoConFiltro({ alertas, paraTi }: VacioConFiltro): { title: string; hint: ReactNode } {
  if (paraTi?.terminos === 0) {
    return {
      title: "Tu perfil no dice qué buscas",
      hint: <>Añade una palabra o un CPV en {enlacePerfil} y aquí quedará lo que encaja.</>,
    };
  }
  if (alertas?.reglasActivas === 0) {
    return {
      title: "No tienes ninguna regla activa",
      hint: <>Crea o reactiva una regla en {enlaceWatchlist} y lo que encuentre se revisará aquí.</>,
    };
  }
  if (paraTi) {
    return {
      title: alertas ? "Nada de tus alertas que sea para ti" : "Nada por revisar que sea para ti",
      hint: (
        <>
          Aquí entra lo que lleva una de tus palabras o tus CPV, es de donde trabajas y cabe en tu importe. Se cambia en{" "}
          {enlacePerfil}. {PUEDE_HABER_MAS}
        </>
      ),
    };
  }
  return {
    title: "Nada por revisar de tus alertas",
    hint: (
      <>
        Aquí entra lo que encuentran tus reglas mientras está abierto y en plazo, hasta que lo sigues, lo descartas o
        abres su oportunidad. {PUEDE_HABER_MAS} Lo que aún no tiene fecha límite está en {enlaceWatchlist}.
      </>
    ),
  };
}

/**
 * La bandeja vacía, diciendo qué hacer (C7.3). `primeras`: el ranking llegó
 * recortado y esas ya las siguió o descartó todas; hay más detrás, así que no
 * está al día.
 */
export function RadarVacio({ filtro, primeras }: { filtro?: VacioConFiltro; primeras?: number }) {
  const withFilters = useWithFilters();
  const verTodo = filtro && (
    <Button type="button" variant="outline" size="sm" onClick={filtro.onQuitar}>
      Ver todo el Radar
    </Button>
  );
  if (primeras) {
    const cuales = filtro?.paraTi ? "para ti" : filtro ? "de tus alertas" : "abiertas";
    return (
      <PanelEmpty
        size="pagina"
        className="md:px-3.5"
        title={`Ya has revisado las ${formatNumber(primeras)} mejores`}
        hint={`Quedan más ${cuales}, con menos puntuación.`}
        action={verTodo ?? <EnlaceIr href={withFilters("/detalle")}>Ver todas en Licitaciones</EnlaceIr>}
      />
    );
  }
  if (!filtro) {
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
  return <PanelEmpty size="pagina" className="md:px-3.5" {...textoConFiltro(filtro)} action={verTodo} />;
}
