"use client";

import * as React from "react";
import { Info, Redo2, RotateCcw, Undo2, type LucideIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Diferido } from "@/components/ui/carga-diferida";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ScopeChip, type Chip } from "@/components/layout/scope-chips";
import { VistasDiferidas } from "@/components/layout/menus-diferidos";
import { ICONO_CONCEPTO } from "@/lib/iconos";
import { cn } from "@/lib/utils";
import { Kbd } from "@/components/ui/kbd";

const IconoBuscar = ICONO_CONCEPTO.buscar;
const IconoFiltrar = ICONO_CONCEPTO.filtrar;

/**
 * Las dos ramas de contenido de la barra de ámbito (`scope-bar.tsx`): la de
 * las pantallas que aplican el ámbito y la de las que no. Comparten la
 * cabecera y el hueco del final, que pinta la barra.
 */

/**
 * «+ Añadir», el disparador del editor del ámbito. Lo comparten el provisional
 * de aquí y el real (`popover-editor-ambito.tsx`); acepta `ref` y el resto de
 * props porque el real va dentro de un `PopoverTrigger asChild`.
 */
export function BotonAnadir({ className, ...props }: React.ComponentProps<"button">) {
  return (
    <button
      type="button"
      aria-haspopup="dialog"
      className={cn(
        "text-tf-meta border-primary-line bg-card text-primary hover:border-primary-line-strong hover:bg-accent inline-flex h-8 flex-none cursor-pointer items-center gap-1.5 rounded-md border px-2.5 font-medium transition-colors md:h-7",
        className,
      )}
      {...props}
    >
      + Añadir
    </button>
  );
}

const cargarPopoverEditor = () =>
  import("@/components/layout/popover-editor-ambito").then((modulo) => modulo.PopoverEditorAmbito);

/** Deshacer o rehacer el ámbito. */
function BotonHistorial({
  nombre,
  icono: Icono,
  activo,
  onClick,
}: {
  nombre: string;
  icono: LucideIcon;
  activo: boolean;
  onClick: () => void;
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button variant="ghost" size="icon-sm" onClick={onClick} disabled={!activo} aria-label={nombre}>
          <Icono aria-hidden="true" />
        </Button>
      </TooltipTrigger>
      <TooltipContent>{nombre}</TooltipContent>
    </Tooltip>
  );
}

/**
 * «Buscar» abre la paleta. El atajo se enseña en un `<kbd>` que el lector de
 * pantalla no lee (lo anuncia `aria-keyshortcuts`), así que el nombre
 * accesible es la palabra que se ve (WCAG 2.5.3); antes era «Abrir búsqueda y
 * comandos» sobre un botón que decía «Buscar ⌘K».
 */
// Acepta `ref` y el resto de props: va dentro de un `TooltipTrigger asChild`,
// que le pasa su ref y sus manejadores. En React 19 `ref` es una prop más.
export function BotonBuscar({
  onSearch,
  onClick,
  className,
  ...props
}: React.ComponentProps<"button"> & { onSearch: () => void }) {
  return (
    <Button
      variant="outline"
      size="sm"
      {...props}
      onClick={(event) => {
        onClick?.(event);
        onSearch();
      }}
      aria-keyshortcuts="Control+K Meta+K"
      // Por debajo de `md` «Buscar» vive en la barra superior (`console-rail.tsx`):
      // aquí, al final de una barra que se desplaza en horizontal, quedaba fuera
      // de la pantalla.
      // Con forma de campo, que es lo que abre: ancho y con el rótulo a la
      // izquierda. Es lo que cede sitio cuando la barra lleva varios chips.
      className={cn(
        "text-muted-foreground hover:text-foreground hidden w-72 min-w-32 shrink justify-start md:inline-flex",
        className,
      )}
    >
      <IconoBuscar aria-hidden="true" />
      Buscar
      <Kbd aria-hidden="true" className="ml-auto">
        ⌘K
      </Kbd>
    </Button>
  );
}

/**
 * Cuándo se actualizaron los datos por última vez. En castellano y sin punto
 * de estado: el color no cambiaba con la antigüedad (salía verde también con
 * «sin registro»), y el pulso infinito se veía cien veces al día.
 */
function textoActualizacion(relative: string | null): string {
  return relative ? `Actualizado ${relative}` : "Sin actualizaciones registradas";
}

/**
 * Contenido de la barra en las pantallas que no aplican el ámbito. Comparte la
 * cabecera con scroll horizontal de la otra rama: sin él, a 375 px el rótulo
 * «Ámbito · no aplica…» más las utilidades medían ~650 px y empujaban el
 * documento entero (el desborde de 274 px de Mi Watchlist y de la Agenda en
 * `responsive.spec.ts`). El rótulo, además, se oculta en móvil.
 */
export function BarraSinAmbito({
  activeCount,
  onReset,
  relative,
  onSearch,
}: {
  activeCount: number;
  onReset: () => void;
  relative: string | null;
  onSearch: () => void;
}) {
  return (
    <>
      {/* Solo con filtros puestos: sin ellos no hay nada que creer filtrado, y la
          frase salía fija en media consola. */}
      {activeCount > 0 && (
        <>
          <Info className="text-muted-foreground h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          {/* Por debajo de `md`, en una línea: encogido hasta su palabra más
              larga ocupaba nueve líneas (144 px) en una barra de 52 que las
              recortaba, y a 375 px solo se leía «no aplica en esta». Desde
              `md` la barra mide unos 700 px o más y el aviso, como mucho, se
              parte en dos líneas que caben: mejor eso que sacar Buscar y
              Exportar de la vista. */}
          <span className="text-tf-meta text-muted-foreground min-w-max md:min-w-auto">
            El ámbito global no aplica en esta pantalla ({activeCount}{" "}
            {activeCount === 1 ? "filtro activo" : "filtros activos"}).
          </span>
          <Button variant="ghost" size="sm" onClick={onReset}>
            <RotateCcw aria-hidden="true" />
            Limpiar
          </Button>
        </>
      )}
      <div className="flex-1" />
      <span className="text-tf-meta text-muted-foreground hidden flex-none sm:inline">
        {textoActualizacion(relative)}
      </span>
      <BotonBuscar onSearch={onSearch} />
    </>
  );
}

/** Contenido de la barra en las pantallas que aplican el ámbito (todo o parte). */
export function BarraConAmbito({
  chips,
  editor,
  editorOpen,
  onEditorOpenChange,
  onAcercarseAlEditor,
  historial,
  outOfScopeCount,
  onClearOutOfScope,
  recuento,
  relative,
  onSearch,
}: {
  chips: Chip[];
  editor: React.ReactNode;
  editorOpen: boolean;
  onEditorOpenChange: (open: boolean) => void;
  /** Puntero o foco sobre «+ Añadir»: el editor está a punto de abrirse. */
  onAcercarseAlEditor: () => void;
  historial: { canUndo: boolean; canRedo: boolean; undo: () => void; redo: () => void };
  outOfScopeCount: number;
  onClearOutOfScope: () => void;
  recuento: string;
  relative: string | null;
  onSearch: () => void;
}) {
  const { canUndo, canRedo, undo, redo } = historial;
  return (
    <>
      <span className="text-tf-body flex flex-none items-center gap-1.5 font-semibold">
        <IconoFiltrar className="text-primary h-4 w-4" aria-hidden="true" />
        Ámbito
      </span>

      {/* Nunca más estrecho que sus chips (`min-w-max`): si la barra no cabe
          —a 375 px siempre; en escritorio, con varios chips o con uno y el
          aviso de filtros que no aplican—, se desplaza ella. Con `min-w-0` era
          el único hijo que cedía ancho (sus hermanos son `flex-none`) y los
          chips se le salían por encima del aviso y del recuento: el `truncate`
          de cada chip solo corta valores de más de 160 px, no los estrecha. */}
      <div data-slot="ambito-chips" className="flex min-w-max items-center gap-1.5">
        {chips.map((chip) => (
          <ScopeChip key={`${chip.key}-${chip.value}`} chip={chip} />
        ))}

        {/* Radix Popover llega después de pintar (`ui/carga-diferida.tsx`). */}
        <Diferido
          cargar={cargarPopoverEditor}
          props={{ open: editorOpen, onOpenChange: onEditorOpenChange, onAcercarse: onAcercarseAlEditor, editor }}
          abreCon="clic"
          montarYa={editorOpen}
          disparador={(eventos) => (
            <BotonAnadir
              aria-expanded={false}
              data-state="closed"
              {...eventos}
              onPointerEnter={() => {
                onAcercarseAlEditor();
                eventos.onPointerEnter();
              }}
              onFocus={() => {
                onAcercarseAlEditor();
                eventos.onFocus();
              }}
            />
          )}
        />
      </div>

      {/* Solo con historial, y detrás de los chips: delante, el primer filtro
          empujaba «+ Añadir» con su editor abierto. */}
      {(canUndo || canRedo) && (
        <div className="flex flex-none items-center gap-1.5">
          <BotonHistorial nombre="Deshacer cambio de ámbito" icono={Undo2} activo={canUndo} onClick={undo} />
          <BotonHistorial nombre="Rehacer cambio de ámbito" icono={Redo2} activo={canRedo} onClick={redo} />
        </div>
      )}

      {/* El caso subconjunto también merece el aviso. Antes solo se decía «el
            ámbito global no aplica» cuando NO aplicaba nada; con una pantalla
            que aplica parte del ámbito —Radar, que filtra por tecnología y por
            nada más— los filtros restantes quedaban activos, visibles en la URL
            y sin efecto, sin que nada lo dijera. Se ofrece quitarlos por
            separado: «Limpiar el ámbito» se llevaría por delante los que sí
            filtran esta pantalla. */}
      {outOfScopeCount > 0 && (
        <div className="flex flex-none items-center gap-1.5">
          <Info className="text-muted-foreground h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span className="text-tf-meta text-muted-foreground">
            {outOfScopeCount === 1
              ? "1 filtro activo no aplica en esta pantalla"
              : `${outOfScopeCount} filtros activos no aplican en esta pantalla`}
          </span>
          <Button variant="ghost" size="sm" onClick={onClearOutOfScope}>
            <RotateCcw aria-hidden="true" />
            {outOfScopeCount === 1 ? "Quitarlo" : "Quitarlos"}
          </Button>
        </div>
      )}

      <div className="flex-1" />

      {/* Por debajo de `lg`, solo el recuento: la fecha de actualización empujaba
          la campana fuera de la pantalla. */}
      <div className="text-tf-meta text-muted-foreground flex flex-none items-center gap-1.5">
        <span className="tf-tnum text-foreground font-semibold">{recuento}</span>
        <span aria-hidden="true" className="hidden lg:inline">
          ·
        </span>
        <span className="hidden lg:inline">{textoActualizacion(relative)}</span>
      </div>

      <VistasDiferidas />

      <Tooltip>
        <TooltipTrigger asChild>
          <BotonBuscar onSearch={onSearch} />
        </TooltipTrigger>
        <TooltipContent>Licitaciones, órganos, empresas y acciones</TooltipContent>
      </Tooltip>
    </>
  );
}
