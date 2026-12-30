"use client";

import * as React from "react";
import type { LicitacionPublica } from "@/lib/publico-api";
import { plazoPresentacion, type Plazo } from "./plazo";

// Sin `cn`: arrastra tailwind-merge (~30 KB) a las páginas públicas, que no lo llevan.

interface PlazoServido {
  /** El que calculó el servidor: es el HTML que se hidrata y lo que queda sin JavaScript. */
  servido: Plazo;
  lic: Pick<LicitacionPublica, "fecha_limite" | "estado">;
}

const MINUTO_MS = 60_000;
const sinSuscripcion = () => () => {};
// Por minutos: la foto tiene que ser estable entre lecturas del mismo render.
const minutoActual = () => Math.floor(Date.now() / MINUTO_MS);
const minutoDelServidor = () => null;

/** El plazo contado desde la visita y no desde que se generó la página (ver `plazoPresentacion`). */
function usePlazoEnVisita({ servido, lic }: PlazoServido): Plazo {
  const minuto = React.useSyncExternalStore<number | null>(sinSuscripcion, minutoActual, minutoDelServidor);
  if (minuto === null) return servido;
  return plazoPresentacion(lic, new Date(minuto * MINUTO_MS)) ?? servido;
}

/**
 * El plazo en la fila de un listado: «Hasta el 4 ene 2027 · quedan 5 días». Lo
 * comparten los hubs y la portada para decir lo mismo del mismo anuncio.
 */
export function PlazoEnFila({ cerrado, ...datos }: PlazoServido & { cerrado: string }) {
  const plazo = usePlazoEnVisita(datos);
  if (plazo.vencido) return `${cerrado} ${plazo.fecha}`;
  if (plazo.cerradoPorEstado) return "Ya no admite ofertas";
  return (
    <>
      Hasta el {plazo.fecha}
      {plazo.resto && (
        <>
          {" · "}
          <span className={`whitespace-nowrap ${plazo.urgente ? "text-foreground font-semibold" : ""}`}>
            {plazo.resto}
          </span>
        </>
      )}
    </>
  );
}

/** El plazo de la ficha: el rótulo cambia si ya venció, y bajo la fecha van los días que quedan. */
export function PlazoEnFicha(datos: PlazoServido) {
  const plazo = usePlazoEnVisita(datos);
  const resto = plazo.cerradoPorEstado ? "Ya no admite ofertas" : plazo.resto;
  return (
    <div>
      <dt className="text-muted-foreground text-sm">{plazo.vencido ? "Plazo cerrado" : "Fecha límite"}</dt>
      <dd className="tf-tnum mt-0.5 text-lg font-semibold">{plazo.fecha}</dd>
      {resto && (
        <dd className={`text-sm first-letter:uppercase ${plazo.urgente ? "font-semibold" : "text-muted-foreground"}`}>
          {resto}
        </dd>
      )}
    </div>
  );
}
