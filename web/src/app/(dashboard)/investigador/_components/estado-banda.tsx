"use client";

/**
 * La banda cuando no hay respuesta, o aún no ha llegado: el mismo montón sobre la malla, que se
 * abre mientras busca, se cierra si no hay filtro para eso y se vacía si no se publica.
 */

import type { ReactNode } from "react";
import { pila } from "../_lib/criba";
import { Granos, Malla } from "./granos";
import { Titulo } from "./respuesta-comun";
import { Banda } from "./sobre-banda";

type Estado = "leyendo" | "buscando" | "no_se_publica" | "sin_filtro" | "fallo";

const Y = 150;
const PASO = 7;
const MONTON = pila(330, 0.5).granos.map(({ x, y }) => ({ x: 280 + x * PASO, y: Y - 4.5 - y * PASO }));
/** Los que ya han pasado la malla. */
const CAEN = [118, 171, 214, 262, 301, 352, 398, 447].map((x, i) => ({ x, y: Y + 13 + (i % 2) * 7 }));
const HUECOS = [
  [253, 135],
  [281, 135],
  [309, 135],
  [267, 111],
  [295, 111],
];

function Dibujo({ estado }: { estado: Estado }) {
  const espera = estado === "leyendo" || estado === "buscando";
  return (
    <svg viewBox="0 0 560 176" aria-hidden="true" fill="none" className="block w-full">
      {estado === "no_se_publica" ? (
        HUECOS.map(([cx, cy]) => (
          <circle key={`${cx}-${cy}`} cx={cx} cy={cy} r="13" className="stroke-rail-muted" strokeDasharray="3 4" />
        ))
      ) : (
        <Granos granos={MONTON} grosor={5.6} className={espera ? "stroke-orilla/60" : "stroke-rio-1"} />
      )}
      {estado === "buscando" && (
        <Granos granos={CAEN} grosor={5.6} className="stroke-orilla animate-pulse motion-reduce:animate-none" />
      )}
      {estado === "sin_filtro" ? (
        <path d={`M0 ${Y}H560`} className="stroke-orilla" strokeWidth="7" />
      ) : (
        <Malla d={estado === "buscando" ? `M0 ${Y}${"h10m7 0".repeat(33)}` : `M0 ${Y}H560`} />
      )}
    </svg>
  );
}

export function EstadoBanda({
  estado,
  titulo,
  detalle,
  acciones,
}: {
  estado: Estado;
  titulo: string;
  detalle?: ReactNode;
  acciones?: ReactNode;
}) {
  return (
    <Banda className="pt-6 pb-0">
      <div className="grid items-end gap-x-8 gap-y-4 md:grid-cols-[minmax(0,1fr)_minmax(0,35rem)]">
        <div className="self-start">
          <Titulo titular={{ primera: titulo, segunda: null, espera: false }}>{detalle}</Titulo>
          {acciones && <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">{acciones}</div>}
        </div>
        <Dibujo estado={estado} />
      </div>
    </Banda>
  );
}
