"use client";

import { useEffect, useRef } from "react";
import {
  AreaChart,
  Bookmark,
  Check,
  ChevronDown,
  Columns3,
  Download,
  Plus,
  Redo2,
  Rows2,
  Rows3,
  Rows4,
  Undo2,
  X,
  type LucideIcon,
} from "lucide-react";
import { CampanaDiferida } from "@/components/layout/menus-diferidos";
import { MARCO } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useDensity } from "@/lib/density";
import { useUiStore } from "@/lib/ui-store";
import { cn } from "@/lib/utils";
import { puestos, SIN_FILTROS } from "../../_lib/en-plazo/filtros";
import { NOMBRE_COLUMNA } from "../../_lib/en-plazo/titular";
import { VISTAS, vistaSobre } from "../../_lib/en-plazo/vistas";
import type { Mesa } from "../../_hooks/use-mesa";
import { CampoFrase } from "./campo-frase";
import { enfocarTitular, Titular, TrozosMovil } from "./titular";

/** Las vistas fijas y, detrás, las que se han guardado con nombre. */
function Vistas({ mesa }: { mesa: Mesa }) {
  const { estado, hoy, filtrar, abrir } = mesa;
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
    <div className="flex [scrollbar-width:none] items-center gap-1 overflow-x-auto max-md:-mx-4 max-md:w-[calc(100%+2rem)] max-md:px-4">
      {/* Sueltas y con «+», no en un grupo cerrado: se suman entre ellas y a los demás filtros. */}
      <div role="group" aria-label="Vistas" className="flex flex-none gap-1.5">
        {VISTAS.map((vista) => {
          const { puesta, deja } = vistaSobre(vista, estado.filtros, hoy);
          const Icono = puesta ? Check : Plus;
          return (
            <Button
              key={vista.nombre}
              variant={puesta ? "tinted" : "quiet"}
              size="sm"
              className="max-md:h-11 md:h-8"
              aria-pressed={puesta}
              onClick={() => filtrar(deja)}
            >
              {vista.acota && <Icono aria-hidden="true" />}
              {vista.nombre}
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

const Filete = () => <span aria-hidden="true" className="bg-rail-line mx-1 h-5 w-px flex-none @max-4xl/banda:hidden" />;
/** El texto de un botón que abre un menú. Con la ficha al lado o en una tableta queda su icono: así es una sola fila. */
const RotuloMenu = ({ children }: { children: string }) => (
  <span className="flex items-center gap-1.5 @max-4xl/banda:sr-only">
    {children}
    <ChevronDown aria-hidden="true" />
  </span>
);

/**
 * La banda de arriba: el titular con los filtros dentro, las vistas y, en una sola fila,
 * lo que cambia la tabla. Hace de barra de ámbito de esta pantalla, así que lleva también
 * la campana.
 */
export function Banda({
  mesa,
  cuantas,
  conFicha,
  perfiles,
  onPerfiles,
  onExportar,
}: {
  mesa: Mesa;
  cuantas: number;
  /** Con la ficha al lado las columnas son fijas: no hay nada que elegir. */
  conFicha: boolean;
  perfiles: boolean;
  onPerfiles: () => void;
  onExportar: () => void;
}) {
  const { estado, filtrar, deshacer, rehacer, abrir, cargando, buscando, volverABuscar } = mesa;
  const { compact, toggleCompact } = useDensity();
  return (
    <header className={cn(MARCO, "@container/banda relative z-20 flex-none")}>
      <div className="flex flex-wrap items-start gap-x-6 gap-y-2 px-4 pt-3 pb-2 md:min-h-[4.75rem] md:px-6 md:pt-4">
        <Titular mesa={mesa} cuantas={cuantas} />
        <div className="flex items-center gap-2 max-md:w-full">
          <Vistas mesa={mesa} />
          <span className="flex-none max-md:hidden">
            <CampanaDiferida />
          </span>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-1 px-4 pb-2.5 md:px-6 md:pb-3">
        <CampoFrase mesa={mesa} />
        <div className="contents max-md:hidden">
          <Button
            variant="ghost"
            size="sm"
            className="md:h-8"
            aria-haspopup="dialog"
            disabled={cargando}
            onClick={(event) => abrir(event.currentTarget, { tipo: "anadir" })}
          >
            <Plus aria-hidden="true" />
            Añadir filtro
          </Button>
          {puestos(estado.filtros).length > 0 && (
            <Button
              variant="ghost"
              size="sm"
              className="md:h-8"
              onClick={() => {
                enfocarTitular();
                filtrar(SIN_FILTROS);
              }}
            >
              <X aria-hidden="true" />
              Quitar todos
            </Button>
          )}
          <Filete />
          <BotonIcono icono={Undo2} nombre="Deshacer" disabled={!deshacer} onClick={() => deshacer?.()} />
          <BotonIcono icono={Redo2} nombre="Rehacer" disabled={!rehacer} onClick={() => rehacer?.()} />
          <Button
            variant="ghost"
            size="sm"
            className="ml-auto md:h-8"
            aria-haspopup="dialog"
            onClick={(event) => abrir(event.currentTarget, { tipo: "agrupar" })}
          >
            <Rows3 aria-hidden="true" />
            <RotuloMenu>{estado.grupo ? `Por ${NOMBRE_COLUMNA[estado.grupo].toLowerCase()}` : "Agrupar"}</RotuloMenu>
          </Button>
          {!conFicha && (
            <Button
              variant="ghost"
              size="sm"
              className="md:h-8"
              aria-haspopup="dialog"
              onClick={(event) => abrir(event.currentTarget, { tipo: "columnas" })}
            >
              <Columns3 aria-hidden="true" />
              <RotuloMenu>Columnas</RotuloMenu>
            </Button>
          )}
          <Filete />
          <span className="contents max-[1100px]:hidden">
            <BotonIcono
              icono={AreaChart}
              nombre={perfiles ? "Ocultar los repartos" : "Ver los repartos"}
              aria-pressed={perfiles}
              onClick={onPerfiles}
            />
          </span>
          <BotonIcono
            icono={compact ? Rows4 : Rows2}
            nombre={compact ? "Filas cómodas" : "Filas compactas"}
            onClick={toggleCompact}
          />
          <BotonIcono
            icono={Download}
            nombre="Exportar la lista"
            disabled={!cuantas || buscando || volverABuscar != null}
            onClick={onExportar}
          />
        </div>
      </div>
      <TrozosMovil mesa={mesa} />
    </header>
  );
}
