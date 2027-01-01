"use client";

/** En qué páginas de los pliegos está lo buscado: el mural de la banda y la tira de una tarjeta. */

import { useMemo, type ReactNode } from "react";
import { nombreCortoOrgano } from "@/lib/organo";
import { cn, formatNumber } from "@/lib/utils";
import { ponerMural, ponerTira, rectangulos, type PaginasPliego, type Tono } from "../_lib/mural";
import type { SearchResult } from "../_lib/types";
import { Franja, Lienzo } from "./granos";

const ANCHO = 1292;
const ALTO = 378;
/** Donde empiezan las páginas: encima va el titular. */
const Y0 = 134;
const PAGINAS = 200;

const EN_BANDA: Record<Tono, string> = {
  nada: "fill-rio-3",
  parte: "fill-orilla/50",
  todo: "fill-rail-foreground",
};
const EN_PAPEL: Record<Tono, string> = { nada: "fill-border", parte: "fill-primary-ramp-2", todo: "fill-primary" };
const TONOS = ["nada", "parte", "todo"] as const;

const paginas = (n: number) => `${formatNumber(n)} ${n === 1 ? "página" : "páginas"}`;

/** La página que se cita en la tarjeta de cada resultado. */
const citaDe = ({ pasaje }: SearchResult, celda: { documento: number; pagina: number }) =>
  pasaje?.documento_id === celda.documento && pasaje.page_number === celda.pagina;

export function MuralPliegos({
  pliegos,
  resultados,
  activo,
  onElegir,
  children,
}: {
  pliegos: readonly PaginasPliego[];
  /** Los de la lista, para el nombre de quien convoca y la página que se cita. */
  resultados: readonly SearchResult[];
  /** El expediente cuya página se señala. */
  activo: string;
  onElegir: (id: string) => void;
  /** El titular, encima. */
  children: ReactNode;
}) {
  const { celda, expedientes } = useMemo(() => ponerMural(pliegos, { ancho: ANCHO, alto: PAGINAS }), [pliegos]);
  const w = celda.w * 0.71;
  const h = celda.h * 0.77;
  const resultadoDe = (id: string) => resultados.find((r) => r.id_externo === id);
  const elegido = resultadoDe(activo);
  const celdas = expedientes.flatMap((e) => e.celdas);
  const citada = elegido && expedientes.find((e) => e.id === activo)?.celdas.find((c) => citaDe(elegido, c));
  const leyenda = [
    citada && { texto: "La que se cita abajo", tono: "fill-sol" },
    { texto: "Con todo lo que buscas", tono: EN_BANDA.todo },
    celdas.some((c) => c.tono === "parte") && { texto: "Solo con parte", tono: EN_BANDA.parte },
  ].filter((l) => !!l);

  return (
    <Lienzo titular={children} sitioTitular="max-w-[80%]" className="aspect-[1292/378]">
      <svg viewBox={`0 0 ${ANCHO} ${ALTO}`} aria-hidden="true" className="absolute size-full overflow-visible">
        <g transform={`translate(0 ${Y0})`}>
          {TONOS.map((tono) => (
            <path key={tono} d={rectangulos(celdas, tono, w, h)} className={EN_BANDA[tono]} />
          ))}
          {citada && (
            <rect
              x={citada.x - celda.w * 0.7}
              y={citada.y - celda.h * 0.7}
              width={celda.w * 1.4}
              height={celda.h * 1.4}
              rx="2"
              strokeWidth="3"
              className="fill-sol stroke-rail"
            />
          )}
        </g>
      </svg>
      <ul className="text-tf-meta absolute top-1 right-0 space-y-1">
        {leyenda.map(({ texto, tono }) => (
          <li key={texto} className="flex items-center gap-2">
            <svg viewBox="0 0 11 16" aria-hidden="true" className="h-4 w-3 flex-none">
              <rect width="11" height="16" className={tono} />
            </svg>
            {texto}
          </li>
        ))}
      </ul>
      <div role="group" aria-label="Páginas de los pliegos">
        {expedientes.map((e, i) => {
          const resultado = resultadoDe(e.id);
          const fin = expedientes[i + 1]?.x ?? ANCHO;
          const nombre = nombreCortoOrgano(resultado?.organo_contratacion ?? resultado?.titulo ?? e.id);
          return (
            <Franja key={e.id} x={e.x} w={fin - e.x} ancho={ANCHO}>
              <button
                type="button"
                aria-pressed={e.id === activo}
                aria-label={`${nombre}: ${formatNumber(e.conTodo)} de ${paginas(e.paginas)} con todo lo que buscas`}
                onClick={() => onElegir(e.id)}
                className="group focus-visible:ring-sol pointer-events-auto flex size-full cursor-pointer flex-col justify-end rounded-md pr-3 text-left focus-visible:ring-2 focus-visible:outline-none"
              >
                <span className="text-tf-meta text-rail-muted block">
                  <strong
                    className={cn(
                      "-ml-1 block w-fit max-w-full truncate rounded-sm px-1 font-semibold",
                      e.id === activo
                        ? "bg-rail-foreground text-rail"
                        : "text-rail-foreground group-hover:bg-rail-hover",
                    )}
                  >
                    {nombre}
                  </strong>
                  {paginas(e.paginas)}
                </span>
              </button>
            </Franja>
          );
        })}
      </div>
    </Lienzo>
  );
}

/** Las páginas del pliego que se cita, con la citada señalada. */
export function TiraPaginas({ pliego, resultado }: { pliego: PaginasPliego; resultado: SearchResult }) {
  const columnas = pliego.paginas > 156 ? 52 : 26;
  const celdas = ponerTira(pliego, columnas);
  const citada = celdas.find((c) => citaDe(resultado, c));
  // Las páginas son más altas que anchas.
  const alto = 1.3;
  const escaladas = celdas.map((c) => ({ ...c, y: c.y * alto }));
  return (
    <svg
      viewBox={`0 0 ${columnas} ${Math.ceil(pliego.paginas / columnas) * alto}`}
      aria-hidden="true"
      className="block w-full max-w-md"
    >
      {TONOS.map((tono) => (
        <path key={tono} d={rectangulos(escaladas, tono, 0.78, 1.06)} className={EN_PAPEL[tono]} />
      ))}
      {citada && (
        <rect
          x={citada.x - 0.44}
          y={citada.y * alto - 0.58}
          width="0.88"
          height="1.16"
          strokeWidth="0.12"
          className="fill-sol stroke-foreground"
        />
      )}
    </svg>
  );
}
