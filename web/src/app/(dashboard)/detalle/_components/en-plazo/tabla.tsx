"use client";

import { useMemo } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { medidas } from "@/lib/medidas";
import { cn } from "@/lib/utils";
import { esCifra } from "../../_lib/en-plazo/catalogo";
import type { Columna, Fila } from "../../_lib/en-plazo/filtros";
import type { ListaEnPlazo } from "../../_hooks/use-lista-en-plazo";
import type { Mesa } from "../../_hooks/use-mesa";
import { Cabecera } from "./cabecera";
import { A_LA_DERECHA_DE_LAS_FIJAS, ANCHO_MINIMO, anchoDe, minimosDe, noCaben } from "./columnas";
import { FilaEnPlazo } from "./fila";
import { ResumenGrupo, VerMas } from "./resumen-grupo";

export interface PropsLista {
  mesa: Mesa;
  lista: ListaEnPlazo;
  detailId: string | null;
  cursor: number;
  marcadas: ReadonlySet<string>;
  esNueva: (fila: Fila) => boolean;
  onAbrir: (indice: number, id: string) => void;
  onMarcar: (id: string) => void;
  /** Marca todas estas o, si ya lo están, las desmarca. */
  onMarcarVarias: (ids: readonly string[]) => void;
}

/** Mientras llega la lista, filas con la forma de las que vendrán. */
function FilasPorVenir({
  columnas,
  fuera,
  compacta,
}: {
  columnas: readonly Columna[];
  fuera: readonly Columna[];
  compacta: boolean;
}) {
  return (
    <tbody aria-hidden="true">
      {Array.from({ length: 9 }, (_, i) => (
        <tr key={i} className={cn("border-divider-subtle border-b", compacta ? "h-9" : "h-17 align-top [&>td]:pt-3")}>
          <td className="pl-6">
            <Skeleton className="h-3.5 w-10" />
          </td>
          <td className="px-2">
            <Skeleton className="h-3.5 w-4/5" />
            {!compacta && <Skeleton className="mt-2 h-3 w-1/2" />}
          </td>
          {columnas.map((columna) => (
            <td key={columna} className={cn("px-2 last:pr-6", fuera.includes(columna) && "max-lg:hidden")}>
              <Skeleton className={cn("h-3.5 w-3/4", esCifra(columna) && "ml-auto")} />
            </td>
          ))}
        </tr>
      ))}
    </tbody>
  );
}

/** La tabla de escritorio: cabecera que ordena y filtra, y las licitaciones, seguidas o en grupos. */
export function TablaEnPlazo({
  mesa,
  lista,
  detailId,
  cursor,
  marcadas,
  esNueva,
  onAbrir,
  onMarcar,
  onMarcarVarias,
  onEnfocar,
  columnas,
  conFicha,
  compacta,
  perfiles,
  esperando,
}: PropsLista & {
  onEnfocar: (indice: number) => void;
  columnas: readonly Columna[];
  /** La ficha está al lado: menos columnas y más estrechas. */
  conFicha: boolean;
  compacta: boolean;
  perfiles: boolean;
  /** Aún no se sabe qué licitaciones hay. */
  esperando: boolean;
}) {
  const { visibles } = lista;
  const ultima = visibles.length - 1;
  // La misma lista mientras no cambie la vista: las filas están memorizadas.
  const fuera = useMemo(() => noCaben(mesa.estado), [mesa.estado]);
  return (
    <table
      ref={medidas(minimosDe(columnas, fuera))}
      className={cn(
        "w-full table-fixed border-collapse",
        !conFicha && ANCHO_MINIMO,
        A_LA_DERECHA_DE_LAS_FIJAS,
        mesa.buscando && "[&>tbody]:opacity-60",
      )}
    >
      <colgroup>
        <col className="w-22" />
        <col />
        {columnas.map((columna) => (
          <col key={columna} className={cn(anchoDe(columna, conFicha), fuera.includes(columna) && "max-lg:hidden")} />
        ))}
        {/* El grupo y «Ver más» abarcan todas: sin esto, las que no salen se llevarían ancho del título. */}
        {fuera.map((columna) => (
          <col key={`hueco-${columna}`} className="w-0 lg:hidden" />
        ))}
      </colgroup>
      <Cabecera
        mesa={mesa}
        columnas={columnas}
        fuera={fuera}
        perfiles={perfiles}
        abierta={detailId ? mesa.todas.find((fila) => fila.id === detailId) : undefined}
        marcadas={visibles.length > 0 && visibles.every((fila) => marcadas.has(fila.id))}
        onMarcarTodas={() => onMarcarVarias(visibles.map((fila) => fila.id))}
      />
      {esperando && <FilasPorVenir columnas={columnas} fuera={fuera} compacta={compacta} />}
      {lista.tramos.map((tramo) => (
        // El tabulador deja la fila enfocada, y lo que lleva dentro, fuera de lo que va pegado arriba: los nombres de
        // columna y el del grupo.
        <tbody
          key={tramo.grupo?.clave ?? ""}
          className={
            tramo.grupo
              ? "[&>tr]:scroll-mt-20 [&>tr>td_:is(button,a)]:scroll-mt-23"
              : "[&>tr]:scroll-mt-9 [&>tr>td_:is(button,a)]:scroll-mt-12"
          }
        >
          {tramo.grupo && (
            <tr>
              <th
                scope="rowgroup"
                colSpan={columnas.length + 2}
                className="bg-secondary sticky top-9 z-[5] p-0 text-left shadow-[inset_0_-1px_hsl(var(--divider))]"
              >
                {/* Al desplazar de lado, el encabezado se queda donde empieza la lista. */}
                <div className="sticky left-0 w-fit max-w-full">
                  <ResumenGrupo
                    mesa={mesa}
                    lista={lista}
                    tramo={tramo}
                    marcadas={marcadas}
                    onMarcarVarias={onMarcarVarias}
                  />
                </div>
              </th>
            </tr>
          )}
          {tramo.filas.map((fila, i) => (
            <FilaEnPlazo
              key={fila.id}
              fila={fila}
              indice={tramo.desde + i}
              columnas={columnas}
              fuera={fuera}
              compacta={compacta}
              sinNegocio={mesa.faltan.includes("basados")}
              abierta={fila.id === detailId}
              marcada={marcadas.has(fila.id)}
              cursor={tramo.desde + i === Math.min(cursor, ultima)}
              nueva={esNueva(fila)}
              onAbrir={onAbrir}
              onMarcar={onMarcar}
              onEnfocar={onEnfocar}
              rotulo={mesa.rotulo}
              abrir={mesa.abrir}
            />
          ))}
          {!tramo.plegado && tramo.quedan > 0 && (
            <tr>
              <td colSpan={columnas.length + 2} className="px-6 py-2.5 text-center">
                <VerMas tramo={tramo} onVerMas={lista.verMas} />
              </td>
            </tr>
          )}
        </tbody>
      ))}
    </table>
  );
}
