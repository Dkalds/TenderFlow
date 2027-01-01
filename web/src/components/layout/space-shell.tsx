"use client";

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { cn } from "@/lib/utils";
import { registrarEvento } from "@/lib/analytics";
import { CONSOLE_SPACES, type ConsoleSpace } from "@/lib/console-spaces";
import { claseContador, claseVista, useTeclasPestanas } from "@/components/console/pestanas";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { CABECERA_MARCO, claseVistaMarco, MARCO, PESTANAS_MARCO } from "@/components/layout/marco";
import { CABECERA_ESPACIO, CUERPO_ESPACIO } from "@/components/layout/space-shell-esqueleto";
import { ScrollEdgeDelProveedor, ScrollEdgeProvider, ScrollEdgeSentinel } from "@/components/layout/scroll-edge";

/**
 * Cabecera de un espacio y su conmutador de vistas.
 *
 * Un espacio agrupa varias rutas del repo que eran el mismo dato con otro
 * corte. La vista vive en `?vista=`, no en el path, y eso es justo lo que hace
 * que **el ámbito y la selección sobrevivan al cambio de corte**: cambiar de
 * vista no navega a otra página, sólo cambia qué se pinta con el mismo ámbito.
 *
 * Y no navega de verdad: `?vista=` se escribe sin pasar por el servidor
 * (`lib/url-superficial.ts`). Ninguna página ni layout de los espacios lee
 * `vista` en servidor —todas las páginas son `"use client"`—, así que la ida y
 * vuelta RSC que costaba cada clic sólo devolvía lo que ya estaba pintado.
 *
 * Las rutas antiguas siguen funcionando: redirigen aquí con su `?vista=`
 * (ver `next.config.ts`), así que ningún marcador se rompe.
 */

export function useSpaceView(space: ConsoleSpace): {
  view: string;
  setView: (view: string) => void;
} {
  const params = useSearchParams();
  const views = space.views ?? [];
  const requested = params.get("vista");
  const view = views.some((candidate) => candidate.key === requested) ? (requested as string) : (views[0]?.key ?? "");

  const setView = React.useCallback(
    (next: string) => {
      const search = queryActual();
      search.set("vista", next);
      // Qué corte se mira, no sólo qué espacio: es el dato que permite fusionar
      // o retirar vistas con uso medido en vez de por intuición.
      registrarEvento("espacio_abierto", { espacio: space.key, origen: "conmutador", vista: next });
      // `replace` y sin navegar: cambiar de corte no es ir a otra página, y
      // llenar el historial de vistas convierte el botón "atrás" en algo
      // inútil. Sin navegación el router tampoco toca el scroll, que es lo que
      // antes había que pedirle con `scroll: false`.
      reemplazarQuery(search);
    },
    [space.key],
  );

  return { view, setView };
}

/** Sin nadie que escuche el cambio de vista, las flechas solo mueven el foco. */
function sinCambio() {}

/** Ids que unen cada pestaña de vista con el cuerpo del espacio. */
export function idsVista(spaceKey: string, vista: string) {
  return { tab: `vistas-${spaceKey}-tab-${vista}`, panel: `vistas-${spaceKey}-panel` };
}

export function SpaceShell({
  spaceKey,
  pestanas,
  view,
  onViewChange,
  viewBadges,
  actions,
  marco,
  bleed = marco,
  pino = false,
  children,
}: {
  spaceKey: string;
  /**
   * Las pestañas de una pantalla que no son vistas del espacio (`?vista=`):
   * dependen del rol o viven en otro parámetro. Se pintan igual.
   */
  pestanas?: readonly { key: string; label: string }[];
  view?: string;
  onViewChange?: (view: string) => void;
  /**
   * Contador por vista, para la vista que tiene trabajo esperando dentro. Lo
   * estrena Empresas: cuántos matches dudosos hay en la cola sólo se veía
   * entrando en ella, así que quien no entraba no sabía que existían. Es
   * opcional en todos los espacios y una vista sin entrada aquí se pinta
   * exactamente igual que antes.
   */
  viewBadges?: Record<string, React.ReactNode>;
  actions?: React.ReactNode;
  /**
   * Sin relleno ni scroll propio: la pantalla gobierna su superficie entera.
   * Lo usan los tableros y las tablas, donde el contenido llega hasta el borde
   * y cada columna hace su propio scroll.
   */
  bleed?: boolean;
  /**
   * La cabecera va sobre el marco, en una fila y sin descripción, para una
   * pantalla que abre con su propia banda de marco: se leen como una sola. El
   * cuerpo queda como con `bleed`.
   */
  marco?: boolean;
  /**
   * La cabecera de siempre con los colores del marco, para un espacio en el que
   * solo una vista abre con la banda (Dirección): con `marco`, el título y las
   * pestañas cambiarían de sitio al pasar de una a otra.
   */
  pino?: boolean;
  children: React.ReactNode;
}) {
  const space = CONSOLE_SPACES.find((candidate) => candidate.key === spaceKey);
  const views = React.useMemo(() => pestanas ?? space?.views ?? [], [pestanas, space]);
  const claves = React.useMemo(() => views.map((item) => item.key), [views]);
  const conPestanas = views.length > 1;
  // La vista activa, o la primera si la pedida no es de este espacio: alguna
  // pestaña tiene que estar en el orden de tabulación.
  const activa = view && claves.includes(view) ? view : claves[0];
  const { ref: refPestanas, onKeyDown } = useTeclasPestanas(claves, activa ?? "", onViewChange ?? sinCambio);

  // En móvil las pestañas no caben y la cabecera se desplaza: la activa se trae
  // a la vista, o al entrar por el `?vista=` de la última quedaba fuera, a la derecha.
  React.useEffect(() => {
    refPestanas.current
      ?.querySelector<HTMLElement>('[aria-selected="true"]')
      ?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [activa, refPestanas]);

  const lista = conPestanas && (
    // Teclado del patrón de pestañas de WAI-ARIA (flechas, Inicio, Fin;
    // solo la activa en el orden de tabulación). Si no caben, se
    // desplaza la fila de pestañas y no la cabecera entera.
    <div
      ref={refPestanas}
      role="tablist"
      aria-label={`Vistas de ${space?.label}`}
      className={cn(
        "flex [scrollbar-width:none] overflow-x-auto [&::-webkit-scrollbar]:hidden",
        marco ? PESTANAS_MARCO : "max-md:desvanecer-derecha -mb-px gap-1 px-1 max-md:pr-8 md:px-3",
      )}
    >
      {views.map((item) => {
        const on = item.key === activa;
        const ids = idsVista(spaceKey, item.key);
        return (
          <button
            key={item.key}
            type="button"
            role="tab"
            id={ids.tab}
            aria-selected={on}
            // Solo la activa: el cuerpo es el panel de la vista que se ve.
            aria-controls={on ? ids.panel : undefined}
            tabIndex={on ? 0 : -1}
            onKeyDown={onKeyDown}
            onClick={() => onViewChange?.(item.key)}
            className={marco ? claseVistaMarco(on) : claseVista(on)}
          >
            {item.label}
            {/* El espacio separa etiqueta y recuento en el nombre
                accesible («Revisión 3», no «Revisión3»). */}
            {viewBadges?.[item.key] != null && (
              <>
                {" "}
                <span className={marco ? "tf-tnum" : claseContador(on)}>{viewBadges[item.key]}</span>
              </>
            )}
          </button>
        );
      })}
    </div>
  );

  // Proveedor propio del borde de scroll. El shell ocupa el alto entero bajo la
  // barra de ámbito y el que scrollea es su cuerpo, no `#main-content`: el
  // centinela del marco no sale nunca de vista en estas pantallas, así que el
  // borde tiene que medirse aquí. El proveedor anidado solo lo ven la cabecera
  // y el cuerpo del espacio; la barra de ámbito sigue leyendo el del marco.
  return (
    <ScrollEdgeProvider>
      <div className="flex h-full min-h-0 flex-col">
        {/* Dos alturas de lectura: arriba, dónde estás (título y descripción) con
            las acciones de la pantalla; debajo, las vistas. El filete de abajo
            es la base de las pestañas y, con `bleed`, el corte con una tabla
            pegada. Sin ninguna de las dos no hay línea: el separador es el
            borde de scroll y en el tope no hay ninguno (apple-design §12). */}
        {marco ? (
          <header className={cn("flex-none", MARCO)}>
            <div className={CABECERA_MARCO}>
              <h1 className="font-display text-tf-title min-w-0 truncate font-semibold">{space?.label}</h1>
              {lista}
              {/* En móvil van junto al título; las que piden una fila entera se
                  marcan con `data-fila-propia` y pasan debajo de las pestañas. */}
              {actions && (
                <div className="ml-auto flex min-w-0 flex-wrap items-center gap-2 max-md:has-data-[fila-propia]:order-last max-md:has-data-[fila-propia]:ml-0">
                  {actions}
                </div>
              )}
            </div>
          </header>
        ) : (
          <header className={cn("flex-none", (bleed || conPestanas) && "border-divider border-b", pino && MARCO)}>
            <div className={cn(CABECERA_ESPACIO, conPestanas ? "pb-2" : "pb-3")}>
              {/* La descripción dice qué trabajo resuelve el espacio, no cómo está
                  montada la pantalla. En móvil y con poco alto cede su línea. */}
              <div className="min-w-0 flex-1 basis-48">
                <h1 className="font-display text-tf-title md:text-tf-display [@media(max-height:42rem)]:text-tf-title truncate font-semibold">
                  {space?.label}
                </h1>
                <p className="text-tf-body text-muted-foreground hidden truncate md:block [@media(max-height:42rem)]:hidden">
                  {space?.description}
                </p>
              </div>
              {actions && <div className="flex min-w-0 flex-wrap items-center gap-2">{actions}</div>}
            </div>
            {lista}
          </header>
        )}
        {!bleed && <ScrollEdgeDelProveedor />}

        {/* `relative` en las dos variantes. Sin un ancestro posicionado, los
            absolutos de dentro —los `sr-only` y los `<select>` nativos ocultos
            que Radix pinta en los formularios— toman el viewport como bloque
            contenedor, y ni `overflow-y-auto` ni `overflow-hidden` los recortan:
            no se desplazan con el cuerpo y, si caen bajo el pliegue, alargan el
            scroll del documento. Lo mismo vale para cualquier caja con scroll
            del dashboard; `e2e/responsive.spec.ts` mide el alto del documento. */}
        <div
          data-slot="space-shell-cuerpo"
          // Con pestañas, el cuerpo es el panel de la vista activa.
          {...(conPestanas && activa
            ? {
                role: "tabpanel",
                id: idsVista(spaceKey, activa).panel,
                "aria-labelledby": idsVista(spaceKey, activa).tab,
              }
            : {})}
          className={cn(
            "relative min-h-0 flex-1",
            bleed ? "overflow-hidden" : cn("overflow-y-auto", CUERPO_ESPACIO),
            // Un píxel por encima de la cabecera: con altos fraccionarios asomaba el fondo claro entre los dos.
            pino && "-mt-px",
          )}
        >
          {!bleed && <ScrollEdgeSentinel />}
          {children}
        </div>
      </div>
    </ScrollEdgeProvider>
  );
}
