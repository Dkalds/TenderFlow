"use client";

import { useEffect, useMemo, useRef } from "react";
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
import { pasa, puestos, SIN_FILTROS } from "../../_lib/en-plazo/filtros";
import { enFrase } from "../../_lib/en-plazo/titular";
import { alPulsarVista, vistasDe, vistaSobre } from "../../_lib/en-plazo/vistas";
import type { Mesa } from "../../_hooks/use-mesa";
import { CampoFrase } from "./campo-frase";
import { enfocarTitular, Titular, TrozosMovil, useTrozos } from "./titular";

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

/** Las vistas fijas, cada una con las que dejaría, y detrás las que se han guardado con nombre. */
function Vistas({ mesa }: { mesa: Mesa }) {
  const { estado, todas, filas, filtros, hoy, cambiar, abrir } = mesa;
  const { plazo } = estado;
  const boton = useRef<HTMLButtonElement>(null);
  // La paleta de comandos también las abre («Vistas guardadas»), desde cualquier pantalla.
  const pedidas = useUiStore((s) => s.savedViewsOpen);
  const setPedidas = useUiStore((s) => s.setSavedViewsOpen);
  useEffect(() => {
    if (!pedidas || !boton.current) return;
    setPedidas(false);
    abrir(boton.current, { tipo: "vistas" });
  }, [pedidas, setPedidas, abrir]);
  const vistas = useMemo(
    () =>
      vistasDe(todas, hoy, plazo).map((vista) => {
        const { con } = vistaSobre(vista, filtros);
        return { vista, n: filas.filter((fila) => pasa(fila, con)).length };
      }),
    [todas, filas, filtros, hoy, plazo],
  );
  const sinCuenta = mesa.cargando || mesa.buscando || mesa.error != null || mesa.volverABuscar != null;

  return (
    // El margen negativo deja sitio al anillo del foco, que la fila que se desliza recortaría.
    // `relative` recorta también sus textos ocultos: sin él ensanchan la pantalla entera del móvil.
    <div className="relative -m-1 flex min-w-0 [scrollbar-width:none] items-center gap-1 overflow-x-auto p-1 max-md:-mx-4 max-md:w-[calc(100%+2rem)] max-md:px-4">
      <ElegirPlazo mesa={mesa} className="md:hidden" />
      {/* Sueltas y con «+», no en un grupo cerrado: se suman entre ellas y a los demás filtros. */}
      <div role="group" aria-label="Vistas" className="flex flex-none gap-1.5">
        {vistas.map(({ vista, n }) => {
          const { puesta } = vistaSobre(vista, estado.filtros);
          const Icono = puesta ? Check : Plus;
          return (
            <Button
              key={vista.nombre}
              variant={puesta ? "tinted" : "quiet"}
              size="sm"
              className="max-md:h-11 md:h-8"
              aria-pressed={puesta}
              onClick={() => cambiar(alPulsarVista(vista, estado))}
            >
              <Icono aria-hidden="true" />
              {vista.nombre}
              {!sinCuenta && (
                <span className="tf-tnum text-tf-meta font-normal opacity-80">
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

const Filete = () => <span aria-hidden="true" className="bg-rail-line mx-1 h-5 w-px flex-none @max-4xl/banda:hidden" />;
/** El texto de un botón de la derecha. Con la ficha al lado o en una tableta queda su icono: así es una sola fila. */
const Rotulo = ({ menu = true, children }: { menu?: boolean; children: string }) => (
  <span className="flex items-center gap-1.5 @max-4xl/banda:sr-only">
    {children}
    {menu && <ChevronDown aria-hidden="true" />}
  </span>
);

/** Las letras de un filtro que caben en el titular con las vistas al lado. */
const LETRAS_AL_LADO = 35;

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
  // Por los filtros aplicados y no por los que se prueban: al arrastrar, las vistas no pueden cambiar de sitio.
  const n = puestos(estado.filtros).length;
  const aplicados = useTrozos({ ...mesa, filtros: estado.filtros });
  const largo = n > 1 || aplicados.some(({ union, texto }) => union.length + texto.length > LETRAS_AL_LADO);
  return (
    <header className={cn(MARCO, "@container/banda relative z-20 flex-none")}>
      <div className="flex flex-wrap items-start gap-x-6 gap-y-2 px-4 pt-3 pb-2 md:min-h-[4.75rem] md:px-6 md:pt-4">
        <Titular mesa={mesa} cuantas={cuantas} conFicha={conFicha} />
        {/* Con dos filtros, o uno largo, el titular necesita la línea entera y las vistas bajan a la suya. */}
        <div className={cn("flex min-w-0 items-center gap-2 max-md:w-full", largo && "md:w-full md:justify-between")}>
          <Vistas mesa={mesa} />
          <span className="flex-none max-md:hidden">
            <CampanaDiferida />
          </span>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-1 px-4 pb-2.5 md:px-6 md:pb-3">
        <ElegirPlazo mesa={mesa} className="mr-2 max-md:hidden" />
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
          {n > 0 && (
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
            <Rotulo>{estado.grupo ? `Por ${enFrase(estado.grupo)}` : "Agrupar"}</Rotulo>
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="md:h-8"
            aria-haspopup="dialog"
            onClick={(event) => abrir(event.currentTarget, { tipo: "columnas" })}
          >
            <Columns3 aria-hidden="true" />
            <Rotulo>Columnas</Rotulo>
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="md:h-8"
            aria-label="Exportar la lista"
            disabled={!cuantas || buscando || volverABuscar != null}
            onClick={onExportar}
          >
            <Download aria-hidden="true" />
            <Rotulo menu={false}>Exportar</Rotulo>
          </Button>
        </div>
      </div>
      <TrozosMovil mesa={mesa} />
    </header>
  );
}
