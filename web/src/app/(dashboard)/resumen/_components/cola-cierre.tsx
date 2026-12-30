"use client";

import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { Check } from "lucide-react";
import { EnlaceIr, PanelError, PanelTitle, SUPERFICIE_PANEL, TONO_PANEL } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { useFilterParams } from "@/lib/filters";
import { cn, diaISO, diaISOEnDias, formatCompactCurrency, formatNumber } from "@/lib/utils";
import { useColaCierre } from "../_hooks/use-cola-cierre";
import { RelojCierre } from "./cifras-graficos";
import { filasQueCaben, horasEnVentana, proximasACerrar, VISIBLES, type FilaCierre } from "./cola-cierre-data";

/**
 * «Cierran en 48 h» — la cola de cierre, no su recuento.
 *
 * Era una tarjeta con un número y una flecha: para saber **qué** vence había
 * que abrir el listado y volver. En una pantalla de entrada cuyo primer trabajo
 * es «¿tengo que hacer algo hoy?», eso convertía la respuesta más urgente en la
 * que más clics costaba. Ahora trae las primeras filas ordenadas por lo que
 * queda, así que se decide sin salir.
 *
 * Tres decisiones que no son de maquetación:
 *
 * 1. **La lista mide lo mismo que el número.** El contador sale de
 *    `/analytics/resumen/hoy` y la lista de `GET /licitaciones/cursor`, y los
 *    dos aplican el ámbito entero con la misma semántica, así que se le manda
 *    tal cual. Antes el contador solo aplicaba fecha, CCAA y tecnología, y la
 *    lista tenía que recortar el ámbito para no quedarse más estrecha que su
 *    propio encabezado.
 * 2. **Solo abiertas, en los dos lados.** `vencen_48h` cuenta con la guardia
 *    de estado (`db/repositories/aggregates.py`) y la lista pide
 *    `solo_abiertas`. Contaba sin ella, y una licitación anulada o ya
 *    adjudicada con plazo mañana salía en rojo en una cola a la que nadie se
 *    puede presentar.
 * 3. **Las horas se redondean hacia abajo.** «9 h» y no «9,4 h»: es un plazo
 *    que se agota, y redondear hacia arriba regala tiempo que no existe.
 *
 * El **reloj de cierre** (`cifras-graficos.tsx`) son las 48 horas en una regla
 * con un punto por expediente traído. Las filas dicen cuáles cierran antes; el
 * reloj, si la cola se amontona esta tarde o viene repartida.
 *
 * **Con uno o dos cierres, cada uno va en grande** (`FilaGrande`), con el título
 * entero y las horas a tamaño de cifra: una fila de 40 px dejaba la columna
 * vacía por debajo. Con más, filas densas: caben las que entren en el alto que
 * da «Tu día» al lado, nunca menos de cuatro. Esa lista va en absoluto dentro de
 * su hueco, así que su alto no empuja la tarjeta y la cuenta no se retroalimenta.
 */

/** Hasta cuántos cierres se enseñan en grande. */
const POCAS = 2;

/** Alto mínimo del hueco de la lista según cuántas filas haya, hasta cuatro. */
const ALTO_MINIMO = ["min-h-0", "min-h-10", "min-h-20", "min-h-30", "min-h-40"] as const;

/**
 * Las filas que caben en el hueco de la lista, medido con un `ResizeObserver`.
 * Empieza en `VISIBLES`, lo mismo que pinta el servidor, para que la
 * hidratación case; sin observador, se queda ahí.
 */
function useFilasQueCaben(hueco: RefObject<HTMLDivElement | null>, activo: boolean): number {
  const [filas, setFilas] = useState(VISIBLES);
  useEffect(() => {
    const nodo = hueco.current;
    if (!activo || !nodo || typeof ResizeObserver === "undefined") return;
    const observador = new ResizeObserver(([entrada]) => {
      if (entrada) setFilas(filasQueCaben(entrada.contentRect.height));
    });
    observador.observe(nodo);
    return () => observador.disconnect();
  }, [hueco, activo]);
  return filas;
}

/**
 * Techo de la petición. La ventana son dos días de cierres —en el corpus real,
 * decenas de expedientes—, así que 200 la cubre entera con holgura y deja el
 * orden por plazo bien resuelto en cliente. Si aun así se quedara corto, la
 * tarjeta lo dice en vez de fingir que las de la lista son las más próximas.
 */
const TECHO = 200;

const FILA = "hover:bg-primary-hover active:bg-primary-selected transition-colors active:duration-0";

function Horas({ horas, className }: { horas: number; className?: string }) {
  return (
    <span className={cn("tf-tnum font-semibold", horas <= 24 ? "text-destructive" : "text-foreground", className)}>
      {horas} h
    </span>
  );
}

/** Un cierre en grande: el título entero y, debajo, cuánto vale y cuánto queda. */
function FilaGrande({ fila }: { fila: FilaCierre }) {
  return (
    <li className="border-divider-subtle border-t first:border-t-0">
      <EnlaceFicha idExterno={fila.id} className={cn(FILA, "-mx-2 flex flex-col gap-2 rounded-md px-2 py-2.5")}>
        <span className="min-w-0">
          <span className="text-tf-lede line-clamp-2 leading-snug font-medium">{fila.titulo}</span>
          <span className="text-tf-meta text-muted-foreground mt-0.5 block truncate">{fila.organo}</span>
        </span>
        <span className="flex items-baseline justify-between gap-3">
          <span className="tf-tnum font-display text-tf-title font-semibold">
            {formatCompactCurrency(fila.importe)}
          </span>
          <Horas horas={fila.horas} className="font-display text-tf-title" />
        </span>
      </EnlaceFicha>
    </li>
  );
}

export function ColaCierre({
  total,
  activas,
  loading,
  href,
  className,
}: {
  /** Recuento autoritativo, el de `/resumen/hoy`. La lista sólo lo desglosa. */
  total: number | undefined;
  /** Las activas del mismo `/resumen/hoy`: el universo del que sale `total`. */
  activas: number | undefined;
  loading: boolean;
  href: string;
  className?: string;
}) {
  const filtros = useFilterParams();

  // Ventana de la consulta: de hoy a pasado mañana. El recorte es por día y el
  // contador por hora —los parámetros aceptan fecha, no timestamp—, así que la
  // petición trae algún cierre de más y el orden por `fecha_limite` lo coloca
  // al final, donde no estorba.
  const ventana = useMemo(() => {
    // eslint-disable-next-line react-hooks/purity
    const ahora = Date.now();
    return {
      cierre_desde: diaISO(ahora),
      cierre_hasta: diaISOEnDias(2, ahora),
    };
  }, []);

  // Sin `with_total`: para saber si la lista se quedó corta basta `has_more`
  // del cursor, sin pagar un COUNT(*). El listado por offset que esto usaba
  // se retira (RFC 2026-09-06); el cursor acepta los mismos filtros.
  const params = useMemo(
    () => ({ ...filtros, ...ventana, solo_abiertas: "true", limit: String(TECHO) }),
    [filtros, ventana],
  );

  const hayCola = (total ?? 0) > 0;

  // Sin cola que desglosar la petición no aporta nada: la tarjeta ya sabe que
  // va a pintar el estado resuelto.
  const cola = useColaCierre(params, hayCola);

  const recortada = cola.data?.has_more === true;
  const cargandoFilas = hayCola && cola.isLoading;
  const conLista = hayCola && !cola.isLoading && !cola.error;
  const enGrande = conLista && (cola.data?.items.length ?? 0) <= POCAS;

  const hueco = useRef<HTMLDivElement>(null);
  const caben = useFilasQueCaben(hueco, conLista && !enGrande);

  const { filas, horas } = useMemo(() => {
    // eslint-disable-next-line react-hooks/purity
    const ahora = Date.now();
    const items = cola.data?.items ?? [];
    return { filas: proximasACerrar(items, ahora, caben), horas: horasEnVentana(items, ahora) };
  }, [cola.data?.items, caben]);

  // Sin nada que cierre, la cola es una línea y no un panel con un cero de
  // titular: un 0 enorme pesaba lo mismo que una urgencia de verdad.
  if (!hayCola && !loading) {
    return (
      <section
        aria-labelledby="resumen-cola-cierre"
        className={cn(
          SUPERFICIE_PANEL,
          "flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 md:px-5",
          className,
        )}
      >
        <h2 id="resumen-cola-cierre" className="text-tf-body font-semibold">
          Cierran en 48 h
        </h2>
        <p className="text-tf-body text-muted-foreground flex min-w-0 items-center gap-1.5">
          <Check className="h-3.5 w-3.5 flex-none" aria-hidden="true" />
          <span>Nada vence en las próximas 48 horas</span>
          {activas != null && <span className="tf-tnum">· {formatNumber(activas)} activas</span>}
        </p>
        <EnlaceIr href={href} className="ml-auto flex-none">
          Ver la cola de cierre
        </EnlaceIr>
      </section>
    );
  }

  return (
    <section
      aria-labelledby="resumen-cola-cierre"
      className={cn(
        SUPERFICIE_PANEL,
        "flex min-w-0 flex-col px-4 py-4 md:p-5",
        // Con cola, el borde avisa; la cifra en rojo dice cuánto. Sin baldosa
        // de icono ni relleno tintado: el énfasis de un panel es su borde.
        hayCola && TONO_PANEL.danger,
        className,
      )}
    >
      <PanelTitle
        as="h2"
        id="resumen-cola-cierre"
        title="Cierran en 48 h"
        actions={<EnlaceIr href={href}>Ver la cola de cierre</EnlaceIr>}
        className="mb-3"
      />
      {loading ? (
        <Skeleton className="mb-3 h-8 w-24 rounded-sm" />
      ) : (
        <p className="mb-3 flex items-baseline gap-2">
          <span className="font-display tf-tnum text-tf-hero text-destructive leading-none">{formatNumber(total)}</span>
          {activas != null && (
            <span className="tf-tnum text-tf-body text-muted-foreground">de {formatNumber(activas)} activas</span>
          )}
        </p>
      )}

      {cargandoFilas &&
        Array.from({ length: VISIBLES }, (_, index) => (
          <Skeleton key={index} className="border-divider-subtle mt-0 h-10 w-full rounded-none border-t" />
        ))}

      {conLista && horas.length > 0 && (
        // En grande va al pie: el alto que sobre queda entre la ficha y la regla.
        <RelojCierre horas={horas} className={enGrande ? "order-last mt-auto pt-3" : "mb-3"} />
      )}

      {conLista &&
        (enGrande ? (
          <ul className="flex flex-col">
            {filas.map((fila) => (
              <FilaGrande key={fila.id} fila={fila} />
            ))}
          </ul>
        ) : (
          // El hueco crece con la tarjeta y la lista va encima en absoluto: así
          // su alto no empuja la tarjeta.
          <div ref={hueco} className={cn("relative flex-1", ALTO_MINIMO[Math.min(filas.length, VISIBLES)])}>
            <ul className="absolute inset-x-0 top-0 flex flex-col">
              {filas.map((fila) => (
                <li key={fila.id} className="border-divider-subtle h-10 border-t">
                  <EnlaceFicha
                    idExterno={fila.id}
                    className={cn(
                      FILA,
                      "-mx-2 grid h-full grid-cols-[minmax(0,1fr)_auto_40px] items-center gap-3 rounded-md px-2",
                    )}
                  >
                    <span className="min-w-0">
                      <span className="text-tf-body block truncate font-medium">{fila.titulo}</span>
                      <span className="text-tf-micro text-muted-foreground block truncate">{fila.organo}</span>
                    </span>
                    <span className="tf-tnum text-tf-meta text-muted-foreground text-right">
                      {formatCompactCurrency(fila.importe)}
                    </span>
                    <Horas horas={fila.horas} className="text-tf-body text-right" />
                  </EnlaceFicha>
                </li>
              ))}
            </ul>
          </div>
        ))}

      {/* El desglose no puede prometer que son «las más próximas» si no
          se trajo la ventana entera: se dice, y el enlace de arriba sigue
          abriendo la cola completa. Sin «de N»: la petición va sin
          `with_total`, así que el total del cursor llega vacío y el recuento
          autoritativo ya está en la cabecera. */}
      {conLista && recortada && (
        <p className="text-tf-micro text-muted-foreground mt-2">
          Ordenadas sobre las {formatNumber(cola.data?.items.length)} primeras: puede quedar fuera alguna que cierre
          antes.
        </p>
      )}

      {hayCola && cola.error && (
        <PanelError
          variant="inline"
          title="No se pudo cargar el desglose"
          message="El recuento de arriba es correcto; lo que falta es la lista."
          error={cola.error}
          onRetry={() => void cola.refetch()}
        />
      )}
    </section>
  );
}
