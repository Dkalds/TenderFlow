"use client";

import { Download, GitCompareArrows, Star, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { descargarBlob } from "@/lib/export";
import { enfocarCursor } from "../_lib/foco";

/** Descarga un CSV ya escrito, con la fecha del día en el nombre. */
export function descargarCsv(csv: string, nombre: string) {
  const filename = `${nombre}_${new Date().toISOString().slice(0, 10)}.csv`;
  // Vía `descargarBlob` y no con un ancla propia: esta exportación se arma en el
  // cliente, no pasa por `/exports/download` y por eso no emitía ningún evento.
  // El BOM delante, como `csvBlob`: sin él Excel lee las tildes como «Ã³».
  descargarBlob(filename, new Blob(["﻿", csv], { type: "text/csv;charset=utf-8" }), "detalle");
}

/**
 * shortcut: cada una es una petición, y la API admite 120 por minuto y por IP, entre todas las rutas: 50, y
 * otras 50 al deshacer. Con más, un alta en bloque en la API.
 */
const MAXIMO_A_SEGUIR = 50;

/** En móvil, el icono con su nombre debajo: así caben las tres en una línea. */
const ACCION =
  "max-md:text-tf-micro max-md:h-12 max-md:min-w-0 max-md:flex-1 max-md:flex-col max-md:gap-0.5 max-md:border-transparent max-md:bg-transparent max-md:px-0.5 max-md:[&_svg]:size-4";

/** Lo que dice un botón y, si no cabe en móvil, lo que se ve allí. */
function Rotulo({ texto, enMovil }: { texto: string; enMovil?: string }) {
  if (!enMovil) return texto;
  return (
    <>
      <span className="max-md:sr-only">{texto}</span>
      <span aria-hidden="true" className="md:hidden">
        {enMovil}
      </span>
    </>
  );
}

/**
 * Barra flotante de selección.
 *
 * Aparece sólo con filas marcadas y agrupa lo que se hace *en bloque*: comparar
 * (2 o 3, que es lo que el comparador sabe pintar), exportar la selección y
 * seguirla entera.
 *
 * En móvil es una línea pegada a la barra inferior, para no tapar la lista. Como allí la
 * cabecera de la tabla no se pinta, lleva su casilla de «seleccionar todas».
 */
export function DetalleSeleccion({
  seleccionadas,
  todasMarcadas,
  onAlternarTodas,
  onComparar,
  onExportar,
  onSeguir,
  onLimpiar,
}: {
  seleccionadas: number;
  todasMarcadas: boolean;
  onAlternarTodas: () => void;
  onComparar: () => void;
  onExportar: () => void;
  onSeguir: () => void;
  onLimpiar: () => void;
}) {
  if (seleccionadas === 0) return null;

  // La barra desaparece al vaciarse la selección: con el foco dentro, caería a
  // `body` y el lector perdería el sitio. Se lleva antes a la licitación del cursor.
  const devolverFoco = () => enfocarCursor({ preventScroll: true });
  const demasiadas = seleccionadas > MAXIMO_A_SEGUIR;

  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-[calc(68px+var(--alto-barra-inferior))] z-40 flex justify-center max-md:bottom-(--alto-barra-inferior)">
      <div
        role="group"
        aria-label="Selección"
        data-seleccion=""
        tabIndex={-1}
        className="tf-glass-strong border-divider animate-in fade-in-0 slide-in-from-bottom-2 pointer-events-auto flex items-center gap-2 rounded-xl border px-3.5 py-2.5 shadow-md max-md:w-full max-md:gap-1 max-md:rounded-none max-md:border-x-0 max-md:border-b-0 max-md:py-1 max-md:pr-1"
      >
        <Checkbox
          className="diana-tactil relative h-3.5 w-3.5 max-md:mr-2 max-md:h-4 max-md:w-4 md:hidden pointer-fine:after:absolute pointer-fine:after:-inset-1.5 pointer-fine:after:content-['']" // la diana de la casilla de cada fila
          aria-label="Seleccionar todas las que se ven"
          checked={todasMarcadas}
          onCheckedChange={() => {
            if (todasMarcadas) devolverFoco();
            onAlternarTodas();
          }}
        />
        <span className="tf-tnum text-tf-body max-md:text-tf-micro font-semibold max-md:w-min max-md:text-center">
          {seleccionadas} {seleccionadas === 1 ? "seleccionada" : "seleccionadas"}
        </span>
        <span className="bg-divider h-4.5 w-px max-md:hidden" aria-hidden="true" />
        <Button
          variant="outline"
          size="sm"
          className={ACCION}
          onClick={onComparar}
          disabled={seleccionadas < 2 || seleccionadas > 3}
        >
          <GitCompareArrows aria-hidden="true" />
          {/* El motivo, en el botón: deshabilitado no recibe el foco, y una pista no llegaría con el teclado. */}
          {seleccionadas > 3 ? (
            <Rotulo texto="Comparar (máximo 3)" enMovil="Máximo 3" />
          ) : seleccionadas < 2 ? (
            <Rotulo texto="Comparar (elige 2 o 3)" enMovil="Elige 2 o 3" />
          ) : (
            <Rotulo texto={`Comparar (${seleccionadas})`} enMovil="Comparar" />
          )}
        </Button>
        <Button variant="outline" size="sm" className={ACCION} onClick={onExportar}>
          <Download aria-hidden="true" />
          <Rotulo texto="Exportar selección" enMovil="Exportar" />
        </Button>
        <Button
          variant="outline"
          size="sm"
          className={ACCION}
          onClick={() => {
            devolverFoco();
            onSeguir();
          }}
          disabled={demasiadas}
        >
          <Star aria-hidden="true" />
          {demasiadas ? (
            <Rotulo texto={`Seguir (máximo ${MAXIMO_A_SEGUIR})`} enMovil={`Máximo ${MAXIMO_A_SEGUIR}`} />
          ) : (
            <Rotulo texto="Seguir" />
          )}
        </Button>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Limpiar selección"
          className="max-md:size-11 max-md:flex-none"
          onClick={() => {
            devolverFoco();
            onLimpiar();
          }}
        >
          <X aria-hidden="true" />
        </Button>
      </div>
    </div>
  );
}
