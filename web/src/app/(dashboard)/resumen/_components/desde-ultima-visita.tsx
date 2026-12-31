"use client";

/**
 * F5.4 — «Qué cambió desde tu última visita».
 *
 * El Resumen ya tenía novedades **de mercado** (la tarjeta «Nuevas» de
 * «Mercado abierto», `_hooks/use-novedades.ts`): qué expedientes nuevos hay en
 * el ámbito. Esta banda responde otra pregunta —qué
 * se ha movido en **lo mío**: los expedientes que sigo, sus pliegos y
 * recursos, y las oportunidades de mi equipo— y la calcula el backend
 * (`GET /analytics/resumen/desde-mi-ultima-visita`), que fusiona las cuatro
 * fuentes y ya trae cada línea redactada. Aquí sólo se pinta.
 *
 * Tres reglas que vienen del endpoint y la pantalla respeta:
 *
 * - **Cero ítems es una banda, no un hueco.** «Sin novedades desde el jueves»
 *   confirma que el producto estaba mirando; una banda ausente se lee como que
 *   la pieza está rota.
 * - **La marca se dice.** `desde` viaja en la respuesta para poder escribir
 *   desde cuándo, en vez de «recientemente».
 * - **El recorte se declara.** Con `ventana_recortada` la última visita es
 *   anterior al tope del backend y la banda empieza en `desde`, no en ella.
 *
 * Sin organización activa el backend sólo mira lo seguido, no el equipo; se
 * pide con la organización activa para que las oportunidades entren.
 *
 * «Marcar todo como visto» mueve la marca a ahora
 * (`POST …/desde-mi-ultima-visita/visto`) sin marcar ninguna notificación
 * concreta, y vuelve a pedir la banda: lo que se ve después es «sin cambios
 * desde ahora», que confirma que la marca se movió. Solo se ofrece con cambios
 * que marcar.
 */

import * as React from "react";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { ChevronRight } from "lucide-react";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { registrarEvento } from "@/lib/analytics";
import type { Schemas } from "@/lib/api-types";
import { cn, formatDateTime, formatRelativeTime } from "@/lib/utils";
import { useDesdeUltimaVisita, useMarcarVisto } from "../_hooks/use-desde-ultima-visita";
import { estiloSubtipo, repartoPorSubtipo, type TramoReparto } from "./novedades-subtipos";

type Novedad = Schemas["Novedad"];

/** Líneas visibles sin desplegar: las que llenan el alto de «Mercado hoy», al lado. */
const VISIBLES = 6;

/**
 * Barra del reparto por clase de cambio, con los recuentos que trae
 * `por_subtipo`. SVG con atributos y no anchos en `style`: `style-src` no lleva
 * `'unsafe-inline'`, y un estilo en línea pintado en servidor se bloquearía
 * (C2.8, scripts/check_inline_styles.py). Lo que dice la barra lo dice también la
 * leyenda en texto, así que la barra es decorativa para el lector.
 */
function BarraReparto({ tramos, total }: { tramos: TramoReparto[]; total: number }) {
  return (
    <svg
      aria-hidden="true"
      viewBox={`0 0 ${total} 1`}
      preserveAspectRatio="none"
      className="h-2 w-full overflow-hidden rounded-full"
    >
      {tramos.map((tramo) => (
        <rect
          key={tramo.clave}
          x={tramo.inicio}
          width={tramo.n}
          height="1"
          fill={tramo.color}
          className="stroke-card"
          strokeWidth="2"
          vectorEffect="non-scaling-stroke"
        />
      ))}
    </svg>
  );
}

function LeyendaReparto({ tramos }: { tramos: TramoReparto[] }) {
  return (
    <ul className="flex flex-wrap gap-x-3 gap-y-1">
      {tramos.map((tramo) => (
        <li key={tramo.clave} className="text-tf-meta text-muted-foreground inline-flex items-center gap-1.5">
          <svg aria-hidden="true" viewBox="0 0 8 8" className="h-2 w-2 flex-none">
            <circle cx="4" cy="4" r="4" fill={tramo.color} />
          </svg>
          {tramo.etiqueta}
          <span className="tf-tnum text-foreground font-semibold">{tramo.n}</span>
        </li>
      ))}
    </ul>
  );
}

function LineaNovedad({ novedad }: { novedad: Novedad }) {
  const { icono: Icono } = estiloSubtipo(novedad.subtipo);
  const contenido = (
    <>
      <Icono className="text-muted-foreground h-4 w-4 flex-none" aria-hidden="true" />
      <span className="min-w-0 flex-1">
        <span className="text-tf-body block truncate font-medium">
          <TituloLicitacion titulo={novedad.titulo} unaLinea="siempre" />
        </span>
        {novedad.detalle && (
          <span className="text-tf-meta text-muted-foreground block truncate">{novedad.detalle}</span>
        )}
      </span>
      {novedad.cuando && (
        <time dateTime={novedad.cuando} className="text-tf-micro text-muted-foreground flex-none whitespace-nowrap">
          {formatRelativeTime(novedad.cuando)}
        </time>
      )}
    </>
  );
  return (
    <li>
      {novedad.licitacion_id ? (
        <EnlaceFicha
          idExterno={novedad.licitacion_id}
          className="hover:bg-primary-hover active:bg-primary-selected -mx-2 flex items-center gap-3 rounded-md px-2 py-1.5 transition-colors active:duration-0"
        >
          {contenido}
        </EnlaceFicha>
      ) : (
        <div className="flex items-center gap-3 py-1.5">{contenido}</div>
      )}
    </li>
  );
}

export function DesdeUltimaVisita() {
  const { data, isPending, isError } = useDesdeUltimaVisita();
  const marcarVisto = useMarcarVisto();
  const medida = React.useRef(false);

  React.useEffect(() => {
    if (!data || medida.current) return;
    medida.current = true;
    registrarEvento("espacio_abierto", {
      espacio: "resumen",
      origen: "pantalla",
      banda: "desde_ultima_visita",
    });
  }, [data]);

  // El alto de la banda con cambios, que es lo habitual y lo que pinta el
  // esqueleto de la ruta (`loading.tsx`): con 44 px la pantalla saltaba
  // ~140 px al llegar el dato.
  if (isPending) return <Skeleton className="h-[180px] w-full rounded-xl" />;
  // Un fallo no tumba el Resumen: la banda es un añadido sobre lo que ya había.
  if (isError || !data) return null;

  const items = data.items ?? [];
  const desde = formatDateTime(data.desde);

  const tramos = repartoPorSubtipo(data.por_subtipo);
  const hayCambios = items.length > 0;

  return (
    // `data-sin-cambios`: la rejilla de la vista le da entonces una fila propia.
    <section
      aria-labelledby="desde-ultima-visita-titulo"
      data-sin-cambios={hayCambios ? undefined : ""}
      className={cn(SUPERFICIE_PANEL, hayCambios ? "px-4 py-4 md:px-5" : "px-4 py-2.5 md:px-5")}
    >
      {/* Dos columnas cuando la banda va a todo el ancho: a la izquierda
          cuánto y de qué clase, a la derecha qué en concreto. Desde `xl` va
          en la columna estrecha junto a «Mercado hoy», y ahí una sola
          columna. Sin cambios, una sola línea que lo dice. */}
      <div
        className={cn(
          "grid gap-x-8 gap-y-3",
          hayCambios && "lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] xl:grid-cols-1",
        )}
      >
        <div className="flex min-w-0 flex-col gap-2">
          {/* Con cambios, la cifra encabeza la banda a tamaño de cifra única
              (`tf-hero`), como el resto de la consola encabeza con su número;
              sin ellos, una línea que lo confirma. Los espacios entre los
              trozos van escritos: sin ellos, el nombre accesible del título
              salía «6cambios en lo que siguesdesde el…». */}
          <h2
            id="desde-ultima-visita-titulo"
            className={cn(
              "flex flex-wrap items-baseline gap-x-2 gap-y-1 font-semibold",
              hayCambios ? "font-display text-tf-lede" : "text-tf-body",
            )}
          >
            {hayCambios ? (
              <>
                <span className="tf-tnum text-tf-hero leading-none">{items.length}</span>{" "}
                <span>{items.length === 1 ? "cambio" : "cambios"} en lo que sigues</span>
              </>
            ) : (
              <span>Sin cambios en lo que sigues</span>
            )}{" "}
            <span className={cn("text-tf-body text-muted-foreground font-sans font-normal", hayCambios && "w-full")}>
              desde el {desde}
            </span>
          </h2>
          {data.ventana_recortada && (
            <p className="text-tf-micro text-muted-foreground -mt-1.5">
              Tu última visita es anterior a esa fecha: no se mira más atrás.
            </p>
          )}
          {hayCambios && tramos.length > 1 && (
            <>
              <BarraReparto tramos={tramos} total={items.length} />
              <LeyendaReparto tramos={tramos} />
            </>
          )}
          {hayCambios && (
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
              {/* Un solo tramo es una barra llena que no reparte nada: basta su nombre. */}
              {tramos.length === 1 && <p className="text-tf-body font-medium">{tramos[0].etiqueta}</p>}
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => marcarVisto.mutate()}
                disabled={marcarVisto.isPending}
                className="text-muted-foreground -mx-2.5"
              >
                {marcarVisto.isPending ? "Marcando…" : "Marcar todo como visto"}
              </Button>
            </div>
          )}
        </div>

        {hayCambios && (
          <div className="min-w-0">
            <ul className="flex flex-col">
              {items.slice(0, VISIBLES).map((novedad, indice) => (
                <LineaNovedad key={`${novedad.subtipo}-${novedad.licitacion_id ?? ""}-${indice}`} novedad={novedad} />
              ))}
            </ul>

            {items.length > VISIBLES && (
              <details className="group">
                <summary className="text-tf-meta text-muted-foreground hover:text-foreground inline-flex min-h-8 cursor-pointer list-none items-center gap-1.5 py-1 transition-colors md:min-h-6">
                  <ChevronRight className="h-3.5 w-3.5 transition-[rotate] group-open:rotate-90" aria-hidden="true" />
                  Ver {items.length - VISIBLES} más
                </summary>
                <ul className="flex flex-col">
                  {items.slice(VISIBLES).map((novedad, indice) => (
                    <LineaNovedad
                      key={`${novedad.subtipo}-${novedad.licitacion_id ?? ""}-${indice + VISIBLES}`}
                      novedad={novedad}
                    />
                  ))}
                </ul>
              </details>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
