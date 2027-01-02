"use client";

import { useMemo } from "react";
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import { DIMENSION, esDimension } from "../../_lib/en-plazo/catalogo";
import type { Columna } from "../../_lib/en-plazo/filtros";
import { enFrase, NOMBRE_COLUMNA } from "../../_lib/en-plazo/titular";
import type { ListaEnPlazo } from "../../_hooks/use-lista-en-plazo";
import type { Contenido, Mesa } from "../../_hooks/use-mesa";
import { MenuColumnas } from "./elegir-columnas";
import { MenuColumna } from "./menu-columna";
import { MenuVistas } from "./menu-vistas";
import { MenuAgrupar, MenuAnadir, MenuEtiqueta, MenuValor } from "./menus";

function nombreDe(contenido: Contenido): string {
  switch (contenido.tipo) {
    case "columna":
      return `Columna ${NOMBRE_COLUMNA[contenido.columna]}`;
    case "valor":
      return `Filtrar por ${enFrase(contenido.d)}`;
    case "anadir":
      return "Añadir filtro";
    case "etiqueta":
      return "Etiqueta";
    case "agrupar":
      return "Agrupar";
    case "columnas":
      return "Columnas";
    default:
      return "Vistas guardadas";
  }
}

interface PropsEmergente {
  mesa: Mesa;
  lista: ListaEnPlazo;
  /** Las columnas que se ven: con la ficha al lado, las que caben de las elegidas. */
  enTabla: readonly Columna[];
}

function Cuerpo({ mesa, lista, enTabla, contenido }: PropsEmergente & { contenido: Contenido }) {
  switch (contenido.tipo) {
    case "columna":
      return (
        <MenuColumna
          mesa={mesa}
          columna={contenido.columna}
          soloFiltro={contenido.soloFiltro}
          ocultable={contenido.columna !== "titulo"}
        />
      );
    case "valor":
      return <MenuValor mesa={mesa} d={contenido.d} valor={contenido.valor} />;
    case "anadir":
      return <MenuAnadir mesa={mesa} />;
    case "etiqueta":
      return <MenuEtiqueta mesa={mesa} />;
    case "agrupar":
      return <MenuAgrupar mesa={mesa} lista={lista} />;
    case "columnas":
      return <MenuColumnas mesa={mesa} enTabla={enTabla} />;
    default:
      return <MenuVistas mesa={mesa} />;
  }
}

/** Los nombres de los órganos empiezan casi todos igual: lo que los distingue está al final. */
const deNombresLargos = (contenido: Contenido) =>
  contenido.tipo === "columna" && esDimension(contenido.columna) && DIMENSION[contenido.columna].largos === true;

/**
 * El único popover de la lista, anclado a lo que se pulsó. Uno y no uno por botón: hay
 * cientos de celdas pulsables, y así Radix y los menús llegan la primera vez que se abre algo.
 */
export function EmergenteEnPlazo({ mesa, lista, enTabla }: PropsEmergente) {
  const { emergente, cerrar } = mesa;
  const ancla = emergente?.ancla;
  // Filtrar puede quitar de la pantalla justo lo que se pulsó: el popover se queda donde estaba.
  const virtual = useMemo(() => {
    const caja = ancla?.getBoundingClientRect() ?? new DOMRect();
    return { current: { getBoundingClientRect: () => (ancla?.isConnected ? ancla.getBoundingClientRect() : caja) } };
  }, [ancla]);
  if (!emergente || !ancla) return null;

  return (
    <Popover open onOpenChange={(abierto) => !abierto && cerrar()}>
      <PopoverAnchor virtualRef={virtual} />
      <PopoverContent
        align="start"
        collisionPadding={12}
        aria-label={nombreDe(emergente.contenido)}
        // Opaco: se abre a caballo entre la banda oscura y la tabla, y el cristal deja media cara gris.
        className={cn("bg-popover!", deNombresLargos(emergente.contenido) ? "w-[26rem]" : "w-80")}
        // Pulsar otra vez el mismo botón lo cierra él: si también lo cerrara el popover, se reabriría.
        onInteractOutside={(event) => {
          if (event.target instanceof Node && ancla.contains(event.target)) event.preventDefault();
        }}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          if (ancla.isConnected) ancla.focus({ preventScroll: true });
        }}
      >
        <Cuerpo mesa={mesa} lista={lista} enTabla={enTabla} contenido={emergente.contenido} />
      </PopoverContent>
    </Popover>
  );
}
