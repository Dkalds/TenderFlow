"use client";

import { Download, GitCompareArrows, Star, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { descargarBlob } from "@/lib/export";
import { buildCsv, type LicitacionParaCsv } from "../_lib/csv";

/** Descarga un CSV ya escrito, con la fecha del día en el nombre. */
export function descargarCsv(csv: string, nombre: string) {
  const filename = `${nombre}_${new Date().toISOString().slice(0, 10)}.csv`;
  // Vía `descargarBlob` y no con un ancla propia: esta exportación se arma en el
  // cliente, no pasa por `/exports/download` y por eso no emitía ningún evento.
  // El BOM delante, como `csvBlob`: sin él Excel lee las tildes como «Ã³».
  descargarBlob(filename, new Blob(["﻿", csv], { type: "text/csv;charset=utf-8" }), "detalle");
}

export const descargarSeleccion = (rows: LicitacionParaCsv[]) => descargarCsv(buildCsv(rows), "seleccion");

/**
 * shortcut: cada una es una petición, y la API admite 120 por minuto y por IP, entre todas las rutas: 50, y
 * otras 50 al deshacer. Con más, un alta en bloque en la API.
 */
const MAXIMO_A_SEGUIR = 50;

/**
 * Barra flotante de selección.
 *
 * Aparece sólo con filas marcadas y agrupa lo que se hace *en bloque*: comparar
 * (2 o 3, que es lo que el comparador sabe pintar), exportar la selección y
 * seguirla entera.
 *
 * En móvil la cabecera de la tabla no se pinta, y con ella su casilla de
 * «seleccionar todas»: aquí la sustituye una casilla junto al recuento, solo
 * por debajo de `md`. Y la barra pasa a dos líneas (recuento y cerrar arriba,
 * acciones debajo): en una sola medía 556 px y a 375 se salía por los lados.
 * La X va en el DOM donde se ve, una por tamaño: con `order` el tabulador la
 * alcanzaría la última estando arriba (WCAG 2.4.3).
 */
export function DetalleSeleccion({
  seleccionadas,
  todasLaPagina,
  onAlternarPagina,
  onComparar,
  onExportar,
  onSeguir,
  onLimpiar,
}: {
  seleccionadas: number;
  todasLaPagina: boolean;
  onAlternarPagina: () => void;
  onComparar: () => void;
  onExportar: () => void;
  onSeguir: () => void;
  onLimpiar: () => void;
}) {
  if (seleccionadas === 0) return null;

  // La barra desaparece al vaciarse la selección: con el foco dentro, caería a
  // `body` y el lector perdería el sitio. Se lleva antes a la fila del cursor.
  const devolverFoco = () =>
    document.querySelector<HTMLElement>('[data-detalle-row="cursor"]')?.focus({ preventScroll: true });
  const limpiar = (className: string) => (
    <Button
      variant="ghost"
      size="icon-sm"
      aria-label="Limpiar selección"
      className={className}
      onClick={() => {
        devolverFoco();
        onLimpiar();
      }}
    >
      <X aria-hidden="true" />
    </Button>
  );

  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-[calc(68px+var(--alto-barra-inferior))] z-40 flex justify-center max-md:px-3">
      <div className="tf-glass-strong border-divider animate-in fade-in-0 slide-in-from-bottom-2 pointer-events-auto flex items-center gap-2 rounded-xl border px-3.5 py-2.5 shadow-md max-md:w-full max-md:flex-wrap">
        <Checkbox
          className="diana-tactil relative h-3.5 w-3.5 md:hidden pointer-fine:after:absolute pointer-fine:after:-inset-1.5 pointer-fine:after:content-['']" // la diana de la casilla de cada fila
          aria-label="Seleccionar todas las filas de la página"
          checked={todasLaPagina}
          onCheckedChange={() => {
            if (todasLaPagina) devolverFoco();
            onAlternarPagina();
          }}
        />
        <span className="tf-tnum text-tf-body font-semibold max-md:mr-auto">
          {seleccionadas} {seleccionadas === 1 ? "seleccionada" : "seleccionadas"}
        </span>
        {limpiar("md:hidden")}
        <span className="bg-divider h-4.5 w-px max-md:hidden" aria-hidden="true" />
        <div className="flex items-center gap-2 max-md:w-full max-md:flex-wrap max-md:[&>*]:flex-auto">
          <Button variant="outline" size="sm" onClick={onComparar} disabled={seleccionadas < 2 || seleccionadas > 3}>
            <GitCompareArrows aria-hidden="true" />
            {/* El motivo, en el botón: deshabilitado no recibe el foco, y una pista no llegaría con el teclado. */}
            Comparar ({seleccionadas > 3 ? "máximo 3" : seleccionadas < 2 ? "elige 2 o 3" : seleccionadas})
          </Button>
          <Button variant="outline" size="sm" onClick={onExportar}>
            <Download aria-hidden="true" />
            {/* En la barra de selección, «Exportar» basta a la vista; el nombre
                accesible sigue siendo el mismo en los dos tamaños. */}
            <span>
              Exportar<span className="max-md:sr-only"> selección</span>
            </span>
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              devolverFoco();
              onSeguir();
            }}
            disabled={seleccionadas > MAXIMO_A_SEGUIR}
          >
            <Star aria-hidden="true" />
            Seguir{seleccionadas > MAXIMO_A_SEGUIR && ` (máximo ${MAXIMO_A_SEGUIR})`}
          </Button>
        </div>
        {limpiar("max-md:hidden")}
      </div>
    </div>
  );
}
