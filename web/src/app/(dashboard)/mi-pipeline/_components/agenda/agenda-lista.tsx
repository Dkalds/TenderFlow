"use client";

/**
 * La cronología: los dos carriles, la barra de filtro y atajos, y las filas
 * agrupadas por los tramos que ya vienen de la API.
 *
 * **Dos carriles y no una lista.** Lo que la organización ya decidió trabajar
 * —plazos, acciones y contratos propios— y lo que las reglas *proponen* son dos
 * trabajos distintos: uno se ejecuta, el otro se tria. Mezclados, cincuenta
 * señales sin triar enterraban las cuatro cosas que vencen esta semana. Repartir
 * por `kind` no es reordenar: dentro de cada carril las filas conservan el orden
 * y el tramo que trae la API (ADR-014).
 *
 * **Sin reglas no hay segundo carril.** Las señales salen de las reglas de Mi
 * Watchlist; quien no tiene ninguna no tiene bandeja, y una pestaña «Por triar
 * · 0» permanente parecía una bandeja ya triada. En su lugar va una línea que
 * dice cómo llenarla.
 *
 * Los conteos de las pestañas y de los tramos describen **lo listado**, no el
 * universo: son el tamaño de la lista que hay debajo. Los agregados sobre el
 * ámbito completo son los contadores de la franja, y esos los calcula la API.
 *
 * **«Por cerrar» se cierra de una vez.** Es el único tramo cuyas filas piden
 * todas lo mismo, y se acumulan: su cabecera ofrece retirarlas juntas, con una
 * sola confirmación que las lista. Actúa sobre lo que se está viendo —con
 * «Solo míos» puesto, solo las mías—, que es lo que el botón tiene debajo.
 *
 * **Los contratos propios que aún no piden nada van al pie, contados.** No se
 * listan (`aunNoPideNada`), pero callarlos haría creer a quien solo tiene de
 * esos que Outvey no los conoce.
 */

import * as React from "react";
import { cn, formatNumber } from "@/lib/utils";
import { useDensity } from "@/lib/density";
import { RUTA_RADAR_ALERTAS } from "@/lib/radar-alertas";
import { EnlaceIr, PanelEmpty, PanelTabs, SUPERFICIE_PANEL } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useModoInspector } from "../../../radar/_hooks/use-media-query";
import type { Agenda } from "../../_hooks/use-agenda";
import { atajosPara } from "./agenda-atajos";
import { AgendaFila } from "./agenda-fila";
import { bandaDe, BANDAS, type Carril, claveDe, CONTADORES, tareasAnidadas } from "./agenda-meta";
import { Kbd } from "@/components/ui/kbd";

const VACIO: Record<Carril, { title: string; hint: string }> = {
  compromisos: {
    title: "Sin compromisos por delante",
    hint: "Abre oportunidades desde el Radar, o apunta una tarea en la ficha de una que ya tengas.",
  },
  triaje: {
    title: "Nada sin triar",
    hint: "Las señales llegan de tus reglas de Mi Watchlist. Crea o afina una para que la bandeja se llene.",
  },
};

export function AgendaLista({ agenda }: { agenda: Agenda }) {
  const compact = useDensity((s) => s.compact);
  // La densidad es de la tabla: la ficha móvil tiene su propio relleno, y
  // apretarla a 6 px de aire vertical no la hace más legible, solo más pequeña.
  const rowPad = compact ? "md:py-1.5" : "md:py-2.5";
  // El inspector de la agenda aparece en el mismo `xl` que el del Radar.
  const modo = useModoInspector();
  const { items, isLoading, activeIndex, carril, filtro, contratosLejanos } = agenda;
  const atajos = atajosPara(items);
  const filtrado = CONTADORES.find((contador) => contador.key === filtro);

  // El scroll de la fila activa vive donde vive la lista: el ref apunta a este
  // contenedor, y sacarlo al hook obligaba a pasearlo por props.
  const listRef = React.useRef<HTMLDivElement>(null);
  React.useEffect(() => {
    const node = listRef.current?.querySelector<HTMLElement>('[data-active="true"]');
    node?.scrollIntoView({ block: "nearest" });
  }, [activeIndex, carril, filtro]);

  return (
    <section className={cn(SUPERFICIE_PANEL, "flex min-w-0 flex-col overflow-hidden md:min-h-0")}>
      <div className="border-divider flex flex-none flex-wrap items-center gap-2 border-b px-3 py-2 md:px-3.5">
        {agenda.sinReglas ? (
          <h2 className="text-tf-body px-1 font-semibold">
            Compromisos{!isLoading && !filtrado && ` · ${formatNumber(items.length)}`}
          </h2>
        ) : (
          // `PanelTabs` trae su propia línea inferior, pensada para separarse
          // del gráfico que hay debajo; aquí la cabecera ya tiene la suya.
          <PanelTabs
            label="Carriles de la agenda"
            value={carril}
            onChange={agenda.setCarril}
            className="border-b-0 pb-0"
            tabs={[
              {
                key: "compromisos" as Carril,
                label: "Compromisos",
                // Sin número mientras carga: un «0» ahí se leía como «no
                // tienes nada» medio segundo antes de que llegara la lista.
                badge: isLoading ? undefined : agenda.conteos.compromisos,
              },
              {
                key: "triaje" as Carril,
                label: "Por triar",
                badge: isLoading ? undefined : agenda.conteos.triaje,
              },
            ]}
          />
        )}
        <Button
          type="button"
          variant={agenda.soloMios ? "tinted" : "quiet"}
          size="sm"
          aria-pressed={agenda.soloMios}
          onClick={agenda.alternarSoloMios}
          className="flex-none"
        >
          Solo míos
        </Button>
        <span className="text-tf-micro text-muted-foreground truncate">
          {isLoading
            ? "Cargando agenda…"
            : // Sin filtro, el recuento ya va en la pestaña o en el título.
              filtrado && `${formatNumber(items.length)} con el filtro «${filtrado.label}»`}
        </span>
        {carril === "triaje" && items.length > 0 && (
          <EnlaceIr href={RUTA_RADAR_ALERTAS} className="text-tf-micro">
            Revisarlas en el Radar
          </EnlaceIr>
        )}
        {agenda.sinReglas && (
          <span className="text-tf-micro text-muted-foreground flex min-w-0 flex-wrap items-center gap-x-1.5">
            Aún no llega nada por triar.
            <EnlaceIr href="/mi-watchlist" className="text-tf-micro">
              Crea tu primera regla
            </EnlaceIr>
          </span>
        )}
        <div className="flex-1" />
        <div className="hidden items-center gap-2 md:flex">
          {atajos.map((shortcut) => (
            <span key={shortcut.key} className="text-tf-micro text-muted-foreground flex items-center gap-1">
              <Kbd>{shortcut.key}</Kbd>
              {shortcut.label}
            </span>
          ))}
        </div>
      </div>

      {/* En móvil la lista crece con su contenido y la que se desplaza es la
          página: una caja con scroll propio (`70vh`) dentro de otra que también
          lo tenía atrapaba el pulgar en la de dentro. Desde `md` la lista ocupa
          el alto que queda y sí lleva el suyo, para que la cabecera, los
          contadores y el inspector no se vayan al desplazarla. */}
      <div
        data-slot="agenda-filas"
        ref={listRef}
        className="relative min-h-[240px] md:min-h-0 md:flex-1 md:overflow-y-auto"
      >
        {isLoading ? (
          <div className="flex flex-col gap-2 p-3.5">
            {Array.from({ length: 8 }, (_, index) => (
              <Skeleton key={index} className="h-10 rounded-md" />
            ))}
          </div>
        ) : items.length === 0 && filtrado ? (
          // El vacío del filtro no es el de la agenda: decir «Sin compromisos
          // por delante» con los demás a un clic habría sido mentira. Pasa al
          // resolver la última fila de un contador con el filtro puesto.
          <PanelEmpty
            title={`Nada en «${filtrado.label}»`}
            hint="Ya no queda ninguna fila en este contador. El resto de tus compromisos sigue ahí."
            action={
              <Button type="button" variant="outline" size="sm" onClick={() => agenda.alternarFiltro(filtrado.key)}>
                Quitar el filtro
              </Button>
            }
          />
        ) : items.length === 0 ? (
          <PanelEmpty
            title={VACIO[carril].title}
            hint={VACIO[carril].hint}
            action={
              <Button type="button" variant="outline" size="sm" onClick={() => agenda.irAlRadar(carril)}>
                Abrir el Radar
              </Button>
            }
          />
        ) : (
          BANDAS.map((banda) => {
            const filas = items
              .map((item, index) => ({ item, index }))
              .filter(({ item }) => bandaDe(item) === banda.key);
            if (!filas.length) return null;
            const anidadas = tareasAnidadas(filas.map(({ item }) => item));
            const porCerrar =
              banda.key === "plazo_pasado"
                ? filas.map(({ item }) => item).filter((item) => item.kind === "pursuit")
                : [];
            return (
              <React.Fragment key={banda.key}>
                {/* Pegajosa solo desde `md`, donde la lista tiene su propio
                    scroll. En móvil se desplaza la página, cuyo cuerpo lleva
                    relleno arriba: una cabecera pegada ahí se quedaba 16 px
                    por debajo del borde, con las filas asomando por encima. */}
                {/* Envuelve: en una ficha estrecha el botón de «Por cerrar»
                    baja debajo del texto en vez de estrujarlo a su lado. */}
                <div className="border-divider bg-card z-10 flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b px-3 py-1 md:sticky md:top-0 md:px-3.5">
                  <div className="min-w-[14rem] flex-1">
                    <p className={cn("text-tf-meta font-semibold", banda.tone)}>
                      {banda.label} · {filas.length}
                    </p>
                    {banda.hint && <p className="text-tf-micro text-muted-foreground max-w-prose">{banda.hint}</p>}
                  </div>
                  {/* Con una sola, su propia fila ya lo ofrece. */}
                  {porCerrar.length > 1 && (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => agenda.pedirRetirada(porCerrar)}
                      className="text-muted-foreground hover:text-foreground flex-none"
                    >
                      Retirar las {formatNumber(porCerrar.length)}
                    </Button>
                  )}
                </div>
                {filas.map(({ item, index }, posicion) => (
                  <AgendaFila
                    key={claveDe(item)}
                    item={item}
                    // En el móvil no hay selección: ni teclado que la mueva ni inspector que la lea.
                    activa={index === activeIndex && modo !== "tarjeta"}
                    anidada={anidadas[posicion]}
                    rowPad={rowPad}
                    filtro={filtro}
                    onSeleccionar={() => agenda.setSelected(index)}
                    onLeer={modo === "anclado" ? undefined : () => agenda.leer(item)}
                    acciones={{
                      onAbrir: () => agenda.abrir(item),
                      onSeguir: () => void agenda.seguir(item),
                      onDescartar: () => agenda.descartar(item),
                      onCompletar: () => agenda.completarTarea(item),
                      onVerCita: () => agenda.verCita(item),
                      onEditarAccion: () => {
                        // El editor está en el inspector; sin él, en su ficha.
                        if (modo !== "anclado") return agenda.leer(item);
                        agenda.setSelected(index);
                        agenda.editarAccion(item);
                      },
                      onVerRenovacion: agenda.verRenovacion,
                      onRetirar: () => agenda.pedirRetirada([item]),
                      onApuntarAccion: (accion, alGuardar) => agenda.apuntarAccion(item, accion, alGuardar),
                      apuntando: agenda.apuntando,
                      onDecidir: (decision, alGuardar) => agenda.decidir(item, decision, alGuardar),
                      decidiendo: agenda.decidiendo,
                      onFijarFechaFin: (fecha, alGuardar) => agenda.fijarFechaFin(item, fecha, alGuardar),
                      guardandoFechaFin: agenda.guardandoFechaFin,
                    }}
                  />
                ))}
              </React.Fragment>
            );
          })
        )}
        {contratosLejanos > 0 && carril === "compromisos" && !filtrado && (
          <p
            className={cn(
              "text-tf-meta text-muted-foreground flex flex-wrap items-center gap-x-2 px-3 py-2.5 md:px-3.5",
              // Debajo del vacío, que va centrado; debajo de las filas, a su margen.
              items.length === 0 && "justify-center",
            )}
          >
            {contratosLejanos === 1
              ? "1 contrato tuyo aún no pide nada."
              : `${formatNumber(contratosLejanos)} contratos tuyos aún no piden nada.`}
            <EnlaceIr href="/oportunidades?vista=cartera">Toda tu cartera</EnlaceIr>
          </p>
        )}
      </div>
    </section>
  );
}
