"use client";

import { useId, useState } from "react";
import { ArrowDown, ArrowLeft, ArrowUp, Ban, ChevronsDownUp, ChevronsUpDown, ListFilter, Plus, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Switch } from "@/components/ui/switch";
import { useEtiquetas } from "@/hooks/use-etiquetas";
import { useDensity } from "@/lib/density";
import { cn } from "@/lib/utils";
import { COLUMNAS, COLUMNAS_INICIALES } from "../../_lib/en-plazo/estado";
import { conValor, filtrada, type Columna, type Dimension } from "../../_lib/en-plazo/filtros";
import { GRUPOS, type AgruparPor } from "../../_lib/en-plazo/orden";
import { NOMBRE_COLUMNA, NOMBRE_GRUPO } from "../../_lib/en-plazo/titular";
import type { ListaEnPlazo } from "../../_hooks/use-lista-en-plazo";
import type { Mesa } from "../../_hooks/use-mesa";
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

/** «Añadir filtro»: se elige la columna, esté o no en la tabla, y se filtra ahí mismo. */
export function MenuAnadir({ mesa }: { mesa: Mesa }) {
  const [elegida, setElegida] = useState<Columna | "etiqueta" | null>(null);
  const etiquetas = useEtiquetas().data ?? [];
  const id = useId();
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
  const opcion = (columna: Columna) => (
    <OpcionMenu
      key={columna}
      puesta={filtrada(mesa.estado.filtros, columna) || undefined}
      onClick={() => setElegida(columna)}
    >
      {NOMBRE_COLUMNA[columna]}
    </OpcionMenu>
  );
  const { columnas } = mesa.estado;
  const otros = COLUMNAS.filter((columna) => !columnas.includes(columna));
  return (
    <div>
      {columnas.length > 0 && (
        <section aria-labelledby={`${id}-tabla`}>
          <h2 id={`${id}-tabla`} className="text-tf-meta text-muted-foreground px-2 pb-1">
            En la tabla
          </h2>
          {columnas.map(opcion)}
          <FileteMenu />
        </section>
      )}
      <section aria-labelledby={`${id}-otros`}>
        <h2 id={`${id}-otros`} className="text-tf-meta text-muted-foreground px-2 pb-1">
          Otros datos
        </h2>
        {otros.map(opcion)}
        {etiquetas.length > 0 && (
          <OpcionMenu puesta={mesa.estado.filtros.etiqueta !== "" || undefined} onClick={() => setElegida("etiqueta")}>
            Etiqueta
          </OpcionMenu>
        )}
      </section>
    </div>
  );
}

export function MenuAgrupar({ mesa, lista }: { mesa: Mesa; lista: ListaEnPlazo }) {
  const { estado, cambiar, cerrar } = mesa;
  const plegar = (plegado: boolean) => {
    cerrar();
    lista.plegarTodos(plegado);
  };
  const opcion = (grupo: AgruparPor | null, nombre: string) => (
    <OpcionMenu
      key={nombre}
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
      <h2 className="text-tf-meta text-muted-foreground px-2 pb-1">Agrupar por</h2>
      {opcion(null, "Sin agrupar")}
      {GRUPOS.map((grupo) => opcion(grupo, NOMBRE_GRUPO[grupo]))}
      {estado.grupo && lista.tramos.length > 1 && (
        <>
          <FileteMenu />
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
    </div>
  );
}

/** Cómo se lee la tabla, que no cambia qué hay en ella: se recuerda en el navegador, no en la URL. */
function OpcionesLectura() {
  const { compact, toggleCompact, repartos, toggleRepartos } = useDensity();
  const opcion = (nombre: string, puesta: boolean, alternar: () => void, className?: string) => (
    <label className={cn("hover:bg-accent text-tf-body flex min-h-8 items-center gap-2 rounded-md px-2", className)}>
      <span className="flex-1">{nombre}</span>
      <Switch checked={puesta} onCheckedChange={alternar} />
    </label>
  );
  return (
    <>
      {/* Por debajo de este ancho los repartos no caben, se pidan o no. */}
      {opcion("Repartos en la cabecera", repartos, toggleRepartos, "max-[1100px]:hidden")}
      {opcion("Filas compactas", compact, toggleCompact)}
    </>
  );
}

/**
 * Qué columnas se ven y en qué orden, y cómo se leen. «Licitación» va siempre la primera;
 * con la ficha al lado las columnas son fijas y solo queda lo segundo.
 */
export function MenuColumnas({ mesa, fijas }: { mesa: Mesa; fijas: boolean }) {
  const { estado, cambiar } = mesa;
  const { columnas } = estado;
  const mover = (columna: Columna, hacia: -1 | 1) => {
    const i = columnas.indexOf(columna);
    const nuevas = [...columnas];
    [nuevas[i], nuevas[i + hacia]] = [nuevas[i + hacia], nuevas[i]];
    cambiar({ columnas: nuevas });
  };
  const ocultas = COLUMNAS.filter((c) => !columnas.includes(c));
  const casilla = (columna: Columna, visible: boolean) => (
    <label className="text-tf-body flex min-w-0 flex-1 cursor-pointer items-center gap-2 py-1.5">
      <Checkbox
        checked={visible}
        onCheckedChange={() =>
          cambiar({ columnas: visible ? columnas.filter((c) => c !== columna) : [...columnas, columna] })
        }
      />
      {NOMBRE_COLUMNA[columna]}
    </label>
  );
  if (fijas) return <OpcionesLectura />;
  return (
    <div>
      <OpcionesLectura />
      <FileteMenu />
      <div className="flex min-h-8 items-center justify-between gap-2 px-2">
        <h2 className="text-tf-body font-semibold">Columnas</h2>
        {columnas.join() !== COLUMNAS_INICIALES.join() && (
          <Button size="xs" variant="link" onClick={() => cambiar({ columnas: COLUMNAS_INICIALES })}>
            Volver a las de siempre
          </Button>
        )}
      </div>
      <ul>
        {columnas.map((columna, i) => (
          <li key={columna} className="hover:bg-accent flex items-center gap-1 rounded-md pr-1 pl-2">
            {casilla(columna, true)}
            <Button
              variant="ghost"
              size="icon-sm"
              disabled={i === 0}
              aria-label={`Subir ${NOMBRE_COLUMNA[columna]}`}
              onClick={() => mover(columna, -1)}
            >
              <ArrowUp aria-hidden="true" />
            </Button>
            <Button
              variant="ghost"
              size="icon-sm"
              disabled={i === columnas.length - 1}
              aria-label={`Bajar ${NOMBRE_COLUMNA[columna]}`}
              onClick={() => mover(columna, 1)}
            >
              <ArrowDown aria-hidden="true" />
            </Button>
          </li>
        ))}
      </ul>
      {ocultas.length > 0 && <FileteMenu />}
      <ul>
        {ocultas.map((columna) => (
          <li key={columna} className="hover:bg-accent flex items-center rounded-md px-2">
            {casilla(columna, false)}
          </li>
        ))}
      </ul>
    </div>
  );
}
