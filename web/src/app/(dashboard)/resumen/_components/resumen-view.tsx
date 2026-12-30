"use client";

import { useCallback, useRef } from "react";
import { ScrollEdgeDelProveedor, ScrollEdgeProvider, ScrollEdgeSentinel } from "@/components/layout/scroll-edge";
import { CABECERA_ESPACIO } from "@/components/layout/space-shell-esqueleto";
import { BarraAsistente } from "@/components/asistente/barra-asistente";
import { Panel } from "@/components/console/panel";
import { CONSOLE_SPACES } from "@/lib/console-spaces";
import { cn } from "@/lib/utils";
import { TuDia } from "./tu-dia";
import { DesdeUltimaVisita } from "./desde-ultima-visita";
import { PrimerosPasos, usePasoPideElPerfil } from "./primeros-pasos";
import { AtencionCards, ColaCierreHoy, useHayCierres48h } from "./atencion-cards";
import { PublicacionesPanel } from "./publicaciones-panel";
import { UltimasPublicaciones } from "./ultimas-publicaciones";
import { AtajosAnalisis } from "./atajos-analisis";
import { ParaTi, useFaltaPerfil } from "./para-ti";
import { TusOportunidades, useSinOportunidades } from "./tus-oportunidades";

/**
 * Resumen — la entrada del producto. Es la parte cliente de la pantalla; el
 * `page.tsx` de servidor la envuelve con el prefetch de sus primeros datos.
 *
 * La página tiene **un foco**, lo que hay que hacer hoy, y va **de dentro hacia
 * fuera** (2026-12-30; antes eran cuatro paneles a mitades iguales y ninguno
 * mandaba). Cada bloque es un panel con su título dentro:
 *
 * 1. **Lo de hoy.** «Tu día» (`GET /pursuits/agenda`) a dos tercios, con el
 *    titular y la acción principal de la pantalla, y «Cierran en 48 h» (la
 *    cola de cierre con su recuento) en la columna estrecha.
 * 2. **Lo tuyo.** «Para ti», lo primero de la bandeja del Radar, a siete
 *    doceavos, y «Tus oportunidades», el tablero de la organización por fases
 *    (`GET /pursuits/metrics`), a cinco.
 * 3. **El mercado.** «Mercado hoy», con el ámbito de la barra: la tira de
 *    cifras y las publicaciones del periodo debajo; al lado, «Lo que sigues»
 *    (F5.4), que sin cambios es una línea a todo el ancho.
 * 4. **La lista.** Últimas publicaciones a todo el ancho.
 *
 * La composición por estado, el mapa por comunidad y los movimientos del
 * mercado salieron del Resumen el 2026-11-16. El análisis del ámbito sigue en
 * Mercado, a un clic desde los atajos de «Mercado hoy»; el feed de movimientos
 * (`GET /eventos`) se quedó sin pantalla.
 *
 * «Primeros pasos» va al pie, salvo en una cuenta sin ningún paso hecho, donde
 * sube arriba del todo (`posicionDe`). Mientras la organización no tenga ninguna
 * oportunidad, lo tuyo va antes que lo de hoy.
 *
 * Desde `xl` cada fila es una rejilla; por debajo las columnas se apilan en
 * ese mismo orden, así que en un teléfono la lectura sigue siendo lo de hoy,
 * lo tuyo y después el mercado.
 *
 * Cada panel pide su propio dato y pinta su propio error. Antes un fallo de
 * `/analytics/overview` dejaba la pantalla entera en una tarjeta de error, con
 * lo que caía también lo que sí había cargado — y en la pantalla de entrada
 * eso se lee como «la aplicación está rota», no como «un panel no responde».
 */
/** Qué trabajo resuelve la pantalla: la misma frase del rail y de la paleta. */
const DESCRIPCION = CONSOLE_SPACES.find((space) => space.key === "resumen")?.description;

export function ResumenView() {
  const contenidoRef = useRef<HTMLDivElement>(null);
  const hayCierres = useHayCierres48h();
  const sinOportunidades = useSinOportunidades();
  // Que no conste a qué se dedica la empresa se dice una vez: en el paso que lo
  // pide si está a la vista, y si no, en «Para ti».
  const sinPerfil = useFaltaPerfil();
  const pasoPideElPerfil = usePasoPideElPerfil();

  /**
   * Al ocultar «Primeros pasos» la sección se desmonta con el foco dentro, y un
   * foco huérfano manda al lector de pantalla al principio del documento. Se
   * recoge en el contenedor de la pantalla, sin arrastrar el scroll: el usuario
   * seguía mirando donde estaba.
   */
  const recogerFoco = useCallback(() => {
    contenidoRef.current?.focus({ preventScroll: true });
  }, []);

  // Fila 1: lo de hoy. Con algo que cierre en 48 h, la cola va al lado y las dos
  // se estiran al mismo alto. Sin nada que cierre, la cola es una línea encima
  // de «Tu día»: un panel con un 0 de titular pesaba como una urgencia.
  //
  // Un solo árbol que cambia de clases: alternar entre rejilla y fragmento
  // remontaba los dos paneles en cada carga del ámbito y perdía la semana
  // desplegada y el foco. Con la semana desplegada, «Tu día» toma la fila entera:
  // sus ocho carriles no caben en dos tercios.
  const filaHoy = (
    <div
      key="hoy"
      className={cn(
        "grid grid-cols-1 gap-4",
        hayCierres && "xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] xl:has-[#resumen-tu-dia-semana]:grid-cols-1",
      )}
    >
      <div className="flex min-w-0 flex-col [&>*]:flex-1">
        <TuDia />
      </div>
      <div className={cn("flex min-w-0 flex-col [&>*]:flex-1", !hayCierres && "order-first")}>
        <ColaCierreHoy />
      </div>
    </div>
  );

  // Fila 2: lo tuyo, la bandeja del Radar y el tablero. Sin oportunidades el
  // tablero es una línea, y la bandeja va a todo el ancho.
  const filaTuyo = (
    <div
      key="tuyo"
      className={cn("grid grid-cols-1 gap-4", !sinOportunidades && "xl:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]")}
    >
      <ParaTi avisarSinPerfil={!pasoPideElPerfil} />
      <TusOportunidades />
    </div>
  );

  return (
    <ScrollEdgeProvider>
      <div className="flex h-full min-h-0 flex-col">
        {/* Borde de scroll y no `border-b` fijo (apple-design §12): quien
            scrollea es el cuerpo de la pantalla, no `#main-content`, así que
            lleva su propio proveedor y en el tope no hay línea. */}
        <ScrollEdgeDelProveedor />

        {/* `relative`, como el cuerpo de `SpaceShell`: el `sr-only` de cada fila
            («Oportunidad · Plazo de presentación:») es absoluto y sin él colgaba
            del viewport; a 375×812 el último estiraba el documento 29 px. */}
        <div ref={contenidoRef} tabIndex={-1} className="relative min-h-0 flex-1 overflow-y-auto pb-8 outline-none">
          <ScrollEdgeSentinel />

          {/* La cabecera de `SpaceShell`, con el asistente de acción. Va dentro
              del scroll: fija, en un teléfono marca, ámbito, título y asistente
              se quedaban con 172 px durante todo el recorrido. Sin «Exportar»:
              la barra de ámbito ya lleva «Exportar ámbito», con el mismo
              endpoint y los mismos filtros. */}
          <header className={cn(CABECERA_ESPACIO, "pb-4")}>
            <div className="min-w-0 flex-1 basis-48">
              <h1 className="font-display text-tf-title md:text-tf-display [@media(max-height:42rem)]:text-tf-title truncate font-semibold">
                Resumen
              </h1>
              {DESCRIPCION && (
                <p className="text-tf-body text-muted-foreground hidden truncate md:block [@media(max-height:42rem)]:hidden">
                  {DESCRIPCION}
                </p>
              )}
            </div>
            <BarraAsistente className="w-full sm:w-[380px]" />
          </header>

          <div className="flex flex-col gap-4 px-4 md:px-6">
            <PrimerosPasos posicion="arriba" onDescartar={recogerFoco} sinPerfil={pasoPideElPerfil && sinPerfil} />

            {/* Filas 1 y 2. Sin ninguna oportunidad abierta lo de hoy está
                vacío por fuerza, y lo que hay que hacer es elegir una: «Para ti»
                pasa delante. Cambia el orden del DOM y no solo el visual, para
                que el teclado siga lo que se ve; con `key`, sin remontar. */}
            {sinOportunidades ? [filaTuyo, filaHoy] : [filaHoy, filaTuyo]}

            {/* Fila 3: el mercado con el ámbito de la barra y lo que cambió en
                lo que sigues. Sin cambios es una línea, y una línea en una
                columna de 480 px era un panel en blanco: baja a su fila. */}
            <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] xl:has-[[data-sin-cambios]]:grid-cols-1">
              <Panel className="flex min-w-0 flex-col gap-4">
                <section aria-labelledby="resumen-mercado" className="contents">
                  {/* Como un `PanelTitle`, pero los atajos bajan de línea: en el
                      hueco de acciones no se parten, y a 375 px sacaban
                      «Órganos» por la derecha y la página hacía scroll
                      horizontal. */}
                  <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                    <h2 id="resumen-mercado" className="text-tf-lede flex-none font-semibold">
                      Mercado hoy
                    </h2>
                    <span className="text-tf-meta text-muted-foreground min-w-0">con el ámbito de la barra</span>
                    <AtajosAnalisis className="sm:ml-auto" />
                  </div>
                  <AtencionCards />
                  <PublicacionesPanel />
                </section>
              </Panel>
              <DesdeUltimaVisita />
            </div>

            {/* Fila 4: la lista. */}
            <UltimasPublicaciones />

            <PrimerosPasos posicion="abajo" onDescartar={recogerFoco} />
          </div>
        </div>
      </div>
    </ScrollEdgeProvider>
  );
}
