"use client";

import dynamic from "next/dynamic";
import { Download, Rows3, SlidersHorizontal } from "lucide-react";
import { MARCO } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import type { Plazo } from "@/lib/plazo-licitaciones";
import { cn } from "@/lib/utils";
import { COLUMNAS, porFamilias } from "../../_lib/en-plazo/catalogo";
import { puestos } from "../../_lib/en-plazo/filtros";
import { gruposDe, leerGrupo } from "../../_lib/en-plazo/grupos";
import { escribirOrden, leerOrden } from "../../_lib/en-plazo/orden";
import { NOMBRE_GRUPO } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";

const FiltrosMovil = dynamic(() => import("./filtros-movil").then((modulo) => modulo.FiltrosMovil), { ssr: false });

/** Las órdenes que se piden con el dedo; las demás, desde la tabla del ordenador. */
const ORDENES: Readonly<Record<Plazo, readonly (readonly [string, string])[]>> = {
  abiertas: [
    ["score.desc", "Mejor Score"],
    ["cierre", "Antes cierran"],
    ["importe.desc", "Más importe"],
    ["importe", "Menos importe"],
    ["publicacion.desc", "Más recientes"],
    ["ccaa", "Comunidad"],
  ],
  cerradas: [
    ["cierre.desc", "Últimas en cerrar"],
    ["adjudicacion.desc", "Últimas adjudicadas"],
    ["adjudicado.desc", "Mayor adjudicación"],
    ["baja_real.desc", "Mayor baja"],
    ["importe.desc", "Más importe"],
    ["importe", "Menos importe"],
    ["ccaa", "Comunidad"],
  ],
  todas: [
    ["publicacion.desc", "Más recientes"],
    ["importe.desc", "Más importe"],
    ["importe", "Menos importe"],
    ["score.desc", "Mejor Score"],
    ["ccaa", "Comunidad"],
  ],
};

/** Lo que en el ordenador hace la cabecera de la tabla: filtrar, ordenar, agrupar y exportar. Se queda arriba al bajar. */
export function BarraMovil({ mesa, cuantas, onExportar }: { mesa: Mesa; cuantas: number; onExportar: () => void }) {
  const { estado, cambiar, hoja } = mesa;
  const n = puestos(estado.filtros).length;
  const actual = escribirOrden(estado.orden);
  const ordenes = ORDENES[estado.plazo];
  return (
    // A 320 px o con la letra al doble, el orden baja a su línea antes que quedarse sin texto. Los altos van en
    // píxeles: la diana no tiene que crecer con la letra, y la barra se queda arriba tapando la lista.
    <div
      className={cn(
        MARCO,
        "@container/barra sticky top-0 z-10 flex flex-none flex-wrap items-center gap-2 px-4 pt-1 pb-2.5 md:hidden",
      )}
    >
      <Button
        variant="ghost"
        className="bg-rail-hover h-[44px] px-3 @max-xs/barra:mr-auto"
        aria-haspopup="dialog"
        disabled={mesa.cargando}
        onClick={hoja.abrir}
      >
        <SlidersHorizontal aria-hidden="true" />
        Filtros{n > 0 && ` (${n})`}
      </Button>
      <label className="min-w-0 flex-1 @max-xs/barra:order-last @max-xs/barra:basis-full">
        <span className="sr-only">Ordenar por</span>
        <select
          value={actual}
          onChange={(event) => cambiar({ orden: leerOrden(event.target.value, COLUMNAS) })}
          className="text-campo border-input bg-rail-hover h-[44px] w-full rounded-md border px-2.5"
        >
          {ordenes.map(([valor, nombre]) => (
            <option key={valor} value={valor}>
              {nombre}
            </option>
          ))}
          {!ordenes.some(([valor]) => valor === actual) && <option value={actual}>Orden de la vista</option>}
        </select>
      </label>
      {/* El desplegable del móvil, con un icono por cara: otro más escrito no cabe en la línea. */}
      <label
        className={cn(
          "has-focus-visible:outline-ring relative grid size-[44px] flex-none place-items-center rounded-md has-focus-visible:outline-2",
          estado.grupo && "bg-rail-hover text-orilla",
        )}
      >
        <span className="sr-only">Agrupar por</span>
        <Rows3 aria-hidden="true" className="h-4 w-4" />
        <select
          value={estado.grupo ?? ""}
          onChange={(event) => cambiar({ grupo: leerGrupo(event.target.value) })}
          className="text-campo absolute inset-0 appearance-none opacity-0"
        >
          <option value="">Sin agrupar</option>
          {porFamilias(gruposDe(estado.plazo)).map(({ nombre, opciones }) => (
            <optgroup key={nombre} label={nombre}>
              {opciones.map((grupo) => (
                <option key={grupo} value={grupo}>
                  {NOMBRE_GRUPO[grupo]}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
      <Button
        variant="ghost"
        size="icon"
        className="size-[44px] flex-none"
        aria-label="Exportar la lista"
        disabled={!cuantas || mesa.buscando || mesa.volverABuscar != null}
        onClick={onExportar}
      >
        <Download aria-hidden="true" />
      </Button>
      {hoja.abierta && <FiltrosMovil mesa={mesa} cuantas={cuantas} />}
    </div>
  );
}
