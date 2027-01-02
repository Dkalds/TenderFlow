"use client";

import { useState } from "react";
import { ArrowLeft, Ban, ChevronsDownUp, ChevronsUpDown, ListFilter, Plus, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useEtiquetas } from "@/hooks/use-etiquetas";
import type { Plazo } from "@/lib/plazo-licitaciones";
import { aplica, COLUMNAS, type Opcion } from "../../_lib/en-plazo/catalogo";
import { conValor, filtrada, type Dimension } from "../../_lib/en-plazo/filtros";
import { gruposDe, type AgruparPor } from "../../_lib/en-plazo/grupos";
import { NOMBRE_COLUMNA, NOMBRE_GRUPO } from "../../_lib/en-plazo/titular";
import type { ListaEnPlazo } from "../../_hooks/use-lista-en-plazo";
import type { Mesa } from "../../_hooks/use-mesa";
import { Familias, nombreDeOpcion } from "./familias";
import { FileteMenu, FiltroDeColumna, OpcionMenu } from "./menu-columna";

/** Al pulsar un valor de una fila: quedarse con él, sumarlo a los que haya o quitarlo de la lista. */
export function MenuValor({ mesa, d, valor }: { mesa: Mesa; d: Dimension; valor: string }) {
  const { estado, filtrar, cerrar, rotulo } = mesa;
  const nombre = rotulo(d, valor);
  const { si } = estado.filtros.cortes[d];
  const aplicar = (gesto: "alterna" | "solo" | "excluye") => () => {
    cerrar();
    filtrar(conValor(estado.filtros, d, valor, gesto));
  };
  const dentro = si.includes(valor);
  return (
    <div>
      <h2 className="text-tf-meta text-muted-foreground px-2 pb-1">{NOMBRE_COLUMNA[d]}</h2>
      {!(dentro && si.length === 1) && (
        <OpcionMenu icono={<ListFilter aria-hidden="true" />} onClick={aplicar("solo")}>
          Ver solo {nombre}
        </OpcionMenu>
      )}
      {si.length > 0 && !dentro && (
        <OpcionMenu icono={<Plus aria-hidden="true" />} onClick={aplicar("alterna")}>
          Sumar {nombre}
        </OpcionMenu>
      )}
      {dentro && (
        <OpcionMenu icono={<X aria-hidden="true" />} onClick={aplicar("alterna")}>
          Quitar {nombre} del filtro
        </OpcionMenu>
      )}
      <OpcionMenu icono={<Ban aria-hidden="true" />} onClick={aplicar("excluye")}>
        Excluir {nombre}
      </OpcionMenu>
    </div>
  );
}

/** Las etiquetas de la organización: el filtro es uno, así que elegir otra la cambia. */
export function ListaEtiquetas({ mesa }: { mesa: Mesa }) {
  const { estado, filtrar } = mesa;
  const etiquetas = useEtiquetas().data ?? [];
  return etiquetas.map(({ id, nombre }) => {
    const puesta = estado.filtros.etiqueta === String(id);
    return (
      <OpcionMenu
        key={id}
        puesta={puesta}
        onClick={() => filtrar({ ...estado.filtros, etiqueta: puesta ? "" : String(id) })}
      >
        {nombre}
      </OpcionMenu>
    );
  });
}

export function MenuEtiqueta({ mesa }: { mesa: Mesa }) {
  return (
    <div>
      <h2 className="text-tf-body px-2 pb-1 font-semibold">Etiqueta</h2>
      <ListaEtiquetas mesa={mesa} />
    </div>
  );
}

/** Lo que se puede filtrar: todas las columnas de lo que se enseña y, si la empresa tiene alguna, sus etiquetas. */
export function useFiltrables(plazo: Plazo): readonly Opcion[] {
  const hayEtiquetas = (useEtiquetas().data ?? []).length > 0;
  return [...COLUMNAS.filter((c) => aplica(c, plazo)), ...(hayEtiquetas ? (["etiqueta"] as const) : [])];
}

/** «Añadir filtro»: se elige la columna, esté o no en la tabla, y se filtra ahí mismo. */
export function MenuAnadir({ mesa }: { mesa: Mesa }) {
  const [elegida, setElegida] = useState<Opcion | null>(null);
  const { filtros, columnas, plazo } = mesa.estado;
  const filtrables = useFiltrables(plazo);
  if (elegida) {
    return (
      <div>
        <Button size="xs" variant="ghost" className="mb-1" onClick={() => setElegida(null)}>
          <ArrowLeft aria-hidden="true" />
          Todos los filtros
        </Button>
        {elegida === "etiqueta" ? (
          <MenuEtiqueta mesa={mesa} />
        ) : (
          <>
            <h2 className="text-tf-body px-2 pb-1 font-semibold">{NOMBRE_COLUMNA[elegida]}</h2>
            <FiltroDeColumna mesa={mesa} columna={elegida} />
          </>
        )}
      </div>
    );
  }
  const puesta = (opcion: Opcion) => (opcion === "etiqueta" ? filtros.etiqueta !== "" : filtrada(filtros, opcion));
  return (
    <div>
      <h2 className="text-tf-body px-2 pb-1.5 font-semibold">Añadir filtro</h2>
      <Familias opciones={filtrables} primero={{ nombre: "En la tabla", opciones: columnas }} buscar="un filtro">
        {(opcion) => (
          <OpcionMenu puesta={puesta(opcion) || undefined} onClick={() => setElegida(opcion)}>
            {nombreDeOpcion(opcion)}
          </OpcionMenu>
        )}
      </Familias>
    </div>
  );
}

const GRUPOS_USADOS: readonly AgruparPor[] = [
  "cierre",
  "importe",
  "tecnologia",
  "ccaa",
  "organo",
  "adjudicatario",
  "score",
];

export function MenuAgrupar({ mesa, lista }: { mesa: Mesa; lista: ListaEnPlazo }) {
  const { estado, cambiar, cerrar } = mesa;
  const grupos = gruposDe(estado.plazo);
  const usados = GRUPOS_USADOS.filter((grupo) => grupos.includes(grupo));
  const plegar = (plegado: boolean) => {
    cerrar();
    lista.plegarTodos(plegado);
  };
  const opcion = (grupo: AgruparPor | null, nombre: string) => (
    <OpcionMenu
      puesta={estado.grupo === grupo}
      onClick={() => {
        cerrar();
        cambiar({ grupo });
      }}
    >
      {nombre}
    </OpcionMenu>
  );
  return (
    <div>
      <h2 className="text-tf-body px-2 pb-1 font-semibold">Agrupar por</h2>
      {opcion(null, "Sin agrupar")}
      {estado.grupo && lista.tramos.length > 1 && (
        <>
          <OpcionMenu
            icono={<ChevronsUpDown aria-hidden="true" />}
            disabled={lista.tramos.every((tramo) => !tramo.plegado)}
            onClick={() => plegar(false)}
          >
            Desplegar todos
          </OpcionMenu>
          <OpcionMenu
            icono={<ChevronsDownUp aria-hidden="true" />}
            disabled={lista.tramos.every((tramo) => tramo.plegado)}
            onClick={() => plegar(true)}
          >
            Plegar todos
          </OpcionMenu>
        </>
      )}
      <FileteMenu />
      <Familias opciones={grupos} primero={{ nombre: "Lo más usado", opciones: usados }} buscar="un dato">
        {(grupo) => opcion(grupo, NOMBRE_GRUPO[grupo])}
      </Familias>
    </div>
  );
}
