"use client";

import { Fragment } from "react";
import { cn } from "@/lib/utils";
import type { Columna, Fila } from "../../_lib/en-plazo/filtros";
import { PAGINA, type ListaEnPlazo } from "../../_hooks/use-lista-en-plazo";
import type { Mesa } from "../../_hooks/use-mesa";
import { Cabecera } from "./cabecera";
import { ANCHO, ANCHO_CON_FICHA, anchoMinimo } from "./columnas";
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
  columnas,
  conFicha,
  compacta,
  perfiles,
  todasMarcadas,
  onMarcarTodas,
}: PropsLista & {
  columnas: readonly Columna[];
  /** La ficha está al lado: menos columnas y más estrechas. */
  conFicha: boolean;
  compacta: boolean;
  perfiles: boolean;
  todasMarcadas: boolean;
  onMarcarTodas: () => void;
}) {
  const ultima = lista.visibles.length - 1;
  return (
    <table
      className={cn(
        "w-full table-fixed border-collapse",
        !conFicha && anchoMinimo(columnas.length),
        mesa.buscando && "[&>tbody]:opacity-60",
      )}
    >
      <colgroup>
        <col className="w-22" />
        <col />
        {columnas.map((columna) => (
          <col key={columna} className={(conFicha && ANCHO_CON_FICHA[columna]) || ANCHO[columna]} />
        ))}
      </colgroup>
      <Cabecera
        mesa={mesa}
        columnas={columnas}
        perfiles={perfiles}
        abierta={detailId ? mesa.todas.find((fila) => fila.id === detailId) : undefined}
        marcadas={todasMarcadas}
        onMarcarTodas={onMarcarTodas}
      />
      {lista.tramos.map((tramo) => (
        <tbody key={tramo.grupo?.clave ?? ""}>
          {tramo.grupo && (
            <tr className="border-divider bg-secondary border-b">
              <th scope="rowgroup" colSpan={columnas.length + 2} className="p-0 text-left">
                <ResumenGrupo
                  grupo={tramo.grupo}
                  plegado={tramo.plegado}
                  hoy={mesa.hoy}
                  onPlegar={() => lista.plegar(tramo.grupo!.clave, !tramo.plegado)}
                />
              </th>
            </tr>
          )}
          {tramo.filas.map((fila, i) => (
            <Fragment key={fila.id}>
              <FilaEnPlazo
                fila={fila}
                indice={tramo.desde + i}
                columnas={columnas}
                compacta={compacta}
                abierta={fila.id === detailId}
                marcada={marcadas.has(fila.id)}
                cursor={tramo.desde + i === Math.min(cursor, ultima)}
                nueva={esNueva(fila)}
                onAbrir={onAbrir}
                onMarcar={onMarcar}
                rotulo={mesa.rotulo}
                abrir={mesa.abrir}
              />
            </Fragment>
          ))}
          {!tramo.plegado && tramo.quedan > 0 && (
            <tr>
              <td colSpan={columnas.length + 2} className="px-6 py-2.5 text-center">
                <VerMas tramo={tramo} paso={PAGINA} onVerMas={lista.verMas} />
              </td>
            </tr>
          )}
        </tbody>
      ))}
    </table>
  );
}
