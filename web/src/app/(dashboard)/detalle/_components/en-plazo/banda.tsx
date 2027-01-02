"use client";

import { useEffect, useRef, useState } from "react";
import { Bookmark, Check, ChevronDown, Columns3, Download, Plus, Redo2, Rows3, Undo2, X } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { Segmented } from "@/components/console/panel";
import { CampanaDiferida } from "@/components/layout/menus-diferidos";
import { MARCO } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { PLAZOS } from "@/lib/plazo-licitaciones";
import { useUiStore } from "@/lib/ui-store";
import { cn, formatNumber } from "@/lib/utils";
import { puestos, SIN_FILTROS } from "../../_lib/en-plazo/filtros";
import { enFrase } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";
import { useVistasRapidas } from "../../_hooks/use-vistas-rapidas";
import { CampoFrase } from "./campo-frase";
import { enfocarTitular, Titular, TrozosMovil } from "./titular";

const PLAZO = { abiertas: "Abiertas", cerradas: "Cerradas", todas: "Todas" };

/** Lo que se puede licitar, lo que ya no o las dos cosas, con los mismos filtros. */
function ElegirPlazo({ mesa: { estado, filtrar }, className }: { mesa: Mesa; className: string }) {
  return (
    <Segmented
      aria-label="Qué licitaciones se ven"
      value={estado.plazo}
      onChange={(plazo) => filtrar(estado.filtros, plazo)}
      options={PLAZOS.map((plazo) => ({ value: plazo, label: PLAZO[plazo] }))}
      className={cn("flex-none flex-nowrap", className)}
    />
  );
}

/**
 * Las vistas fijas, cada una con las que dejaría, y detrás las que se han guardado con nombre. Con la ficha al
 * lado o en una tableta, las fijas se quedan en el menú: el sitio es para el titular y la tabla.
 */
function Vistas({ mesa }: { mesa: Mesa }) {
  const { cambiar, abrir } = mesa;
  const rapidas = useVistasRapidas(mesa);
  const boton = useRef<HTMLButtonElement>(null);
  // La paleta de comandos también las abre («Vistas guardadas»), desde cualquier pantalla.
  const pedidas = useUiStore((s) => s.savedViewsOpen);
  const setPedidas = useUiStore((s) => s.setSavedViewsOpen);
  useEffect(() => {
    if (!pedidas || !boton.current) return;
    setPedidas(false);
    abrir(boton.current, { tipo: "vistas" });
  }, [pedidas, setPedidas, abrir]);

  return (
    // El margen negativo deja sitio al anillo del foco, que la fila que se desliza recortaría.
    // `relative` recorta también sus textos ocultos: sin él ensanchan la pantalla entera del móvil.
    <div className="relative -m-1 flex min-w-0 [scrollbar-width:none] items-center gap-1 overflow-x-auto p-1 max-md:-mx-4 max-md:w-[calc(100%+2rem)] max-md:px-4">
      <ElegirPlazo mesa={mesa} className="md:hidden" />
      {/* Sueltas y con «+», no en un grupo cerrado: se suman entre ellas y a los demás filtros. */}
      <div role="group" aria-label="Vistas" className="flex flex-none gap-1.5 md:@max-6xl/banda:hidden">
        {rapidas.map(({ nombre, puesta, deja, n }) => {
          const Icono = puesta ? Check : Plus;
          return (
            <Button
              key={nombre}
              variant={puesta ? "tinted" : "quiet"}
              size="sm"
              className="max-md:h-11 md:h-8"
              aria-pressed={puesta}
              onClick={() => cambiar(deja)}
            >
              <Icono aria-hidden="true" />
              {nombre}
              {n != null && (
                // Puesta no se atenúa: sobre el fondo teñido no se leería.
                <span className={cn("tf-tnum text-tf-meta font-normal", !puesta && "opacity-80")}>
                  <span className="sr-only">, </span>
                  {formatNumber(n)}
                </span>
              )}
            </Button>
          );
        })}
      </div>
      <Button
        ref={boton}
        variant="ghost"
        size="sm"
        className="flex-none max-md:h-11 md:h-8"
        aria-haspopup="dialog"
        onClick={(event) => abrir(event.currentTarget, { tipo: "vistas" })}
      >
        <Bookmark aria-hidden="true" />
        Mis vistas
      </Button>
    </div>
  );
}

function BotonIcono({
  icono: Icono,
  nombre,
  ...props
}: React.ComponentProps<typeof Button> & { icono: LucideIcon; nombre: string }) {
  return (
    <Tooltip>
      {/* El `span` recibe el puntero también con el botón deshabilitado. */}
      <TooltipTrigger asChild>
        <span className="inline-flex">
          <Button variant="ghost" size="icon-sm" className="md:size-8" aria-label={nombre} {...props}>
            <Icono aria-hidden="true" />
          </Button>
        </span>
      </TooltipTrigger>
      <TooltipContent>{nombre}</TooltipContent>
    </Tooltip>
  );
}

const Filete = () => <span aria-hidden="true" className="bg-rail-line mx-1 h-5 w-px flex-none @max-6xl/banda:hidden" />;

/** Un mando de la fila. Con la ficha al lado o en una tableta queda su icono, y así es una sola fila. */
function Mando({
  icono: Icono,
  nombre,
  menu,
  className,
  ...props
}: React.ComponentProps<typeof Button> & { icono: LucideIcon; nombre: string; menu?: boolean }) {
  const texto = useRef<HTMLSpanElement>(null);
  const [aLaVista, setALaVista] = useState(false);
  return (
    <Tooltip onOpenChange={(abre) => abre && setALaVista(texto.current!.offsetWidth > 1)}>
      {/* En un `span`, como en `BotonIcono`. */}
      <TooltipTrigger asChild>
        <span className={cn("inline-flex", className)}>
          <Button variant="ghost" size="sm" className="md:h-8 @max-6xl/banda:w-8 @max-6xl/banda:px-0" {...props}>
            <Icono aria-hidden="true" />
            <span ref={texto} className="flex items-center gap-1.5 @max-6xl/banda:sr-only">
              {nombre}
              {menu && <ChevronDown aria-hidden="true" />}
            </span>
          </Button>
        </span>
      </TooltipTrigger>
      {/* Con el nombre a la vista sobra. */}
      <TooltipContent className={cn(aLaVista && "hidden")}>{nombre}</TooltipContent>
    </Tooltip>
  );
}

/**
 * La banda de arriba: el titular con los filtros dentro, las vistas y, en una sola fila,
 * lo que cambia la tabla. Hace de barra de ámbito de esta pantalla, así que lleva también
 * la campana.
 */
export function Banda({
  mesa,
  cuantas,
  conFicha,
  onExportar,
}: {
  mesa: Mesa;
  cuantas: number;
  conFicha: boolean;
  onExportar: () => void;
}) {
  const { estado, filtrar, deshacer, rehacer, abrir, cargando, buscando, volverABuscar } = mesa;
  return (
    <header className={cn(MARCO, "@container/banda relative z-20 flex-none")}>
      {/* El alto es el de un titular de dos líneas: poner o quitar filtros no mueve la tabla. */}
      <div className="flex items-start gap-x-6 gap-y-2 px-4 pt-3 pb-2 max-md:flex-wrap md:min-h-[4.75rem] md:px-6 md:pt-4">
        <Titular mesa={mesa} cuantas={cuantas} conFicha={conFicha} />
        <div className="flex min-w-0 items-center gap-2 max-md:w-full md:flex-none">
          <Vistas mesa={mesa} />
          <span className="flex-none max-md:hidden">
            <CampanaDiferida />
          </span>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-1 px-4 pb-2.5 md:px-6 md:pb-3 @max-6xl/banda:gap-0">
        <ElegirPlazo mesa={mesa} className="mr-2 max-md:hidden" />
        <CampoFrase mesa={mesa} />
        <div className="contents max-md:hidden">
          <Mando
            icono={Plus}
            nombre="Añadir filtro"
            aria-haspopup="dialog"
            disabled={cargando}
            onClick={(event) => abrir(event.currentTarget, { tipo: "anadir" })}
          />
          {puestos(estado.filtros).length > 0 && (
            <Mando
              icono={X}
              nombre="Quitar todos"
              onClick={() => {
                enfocarTitular();
                filtrar(SIN_FILTROS);
              }}
            />
          )}
          <Filete />
          <BotonIcono icono={Undo2} nombre="Deshacer" disabled={!deshacer} onClick={() => deshacer?.()} />
          <BotonIcono icono={Redo2} nombre="Rehacer" disabled={!rehacer} onClick={() => rehacer?.()} />
          <Mando
            icono={Rows3}
            nombre={estado.grupo ? `Por ${enFrase(estado.grupo)}` : "Agrupar"}
            menu
            className="ml-auto"
            aria-haspopup="dialog"
            onClick={(event) => abrir(event.currentTarget, { tipo: "agrupar" })}
          />
          <Mando
            icono={Columns3}
            nombre="Columnas"
            menu
            aria-haspopup="dialog"
            onClick={(event) => abrir(event.currentTarget, { tipo: "columnas" })}
          />
          <Mando
            icono={Download}
            nombre="Exportar"
            aria-label="Exportar la lista"
            disabled={!cuantas || buscando || volverABuscar != null}
            onClick={onExportar}
          />
        </div>
      </div>
      <TrozosMovil mesa={mesa} />
    </header>
  );
}
