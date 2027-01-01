"use client";

import type { ReactNode } from "react";
import { ArrowDown, ArrowUp, Check, EyeOff, ListPlus, Rows3 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/kbd";
import { cn } from "@/lib/utils";
import { esDimension, filtrada, sinColumna, type Columna } from "../../_lib/en-plazo/filtros";
import { EMPIEZA_DESC, GRUPOS, type AgruparPor, type ColumnaTabla } from "../../_lib/en-plazo/orden";
import { NOMBRE_COLUMNA } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";
import { EditorTramo } from "./editor-tramo";
import { ListaValores } from "./lista-valores";

/** Una línea pulsable de un menú de la lista. */
export function OpcionMenu({
  icono,
  puesta,
  detalle,
  className,
  children,
  ...props
}: React.ComponentProps<"button"> & {
  icono?: ReactNode;
  puesta?: boolean;
  /** A la derecha: el atajo que hace lo mismo. */
  detalle?: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={puesta}
      className={cn(
        "tf-pressable hover:bg-accent text-tf-body flex min-h-8 w-full items-center gap-2 rounded-md px-2 py-1 text-left disabled:pointer-events-none disabled:opacity-50 max-md:min-h-11 [&>svg]:h-4 [&>svg]:w-4 [&>svg]:flex-none",
        puesta && "font-semibold",
        className,
      )}
      {...props}
    >
      {icono}
      <span className="min-w-0 flex-1 truncate">{children}</span>
      {detalle}
      {puesta && <Check aria-hidden="true" className="text-primary" />}
    </button>
  );
}

export const FileteMenu = () => <hr className="border-divider -mx-2 my-2" />;

/** Cómo se dicen los dos sentidos de cada columna: `[ascendente, descendente]`. */
const SENTIDOS: Partial<Record<ColumnaTabla, readonly [string, string]>> = {
  importe: ["De menor a mayor", "De mayor a menor"],
  score: ["De menor a mayor", "De mayor a menor"],
  cierre: ["Primero lo que antes cierra", "Primero lo que más tarda"],
  publicacion: ["Primero lo más antiguo", "Primero lo más reciente"],
};

function Ordenar({ mesa, columna }: { mesa: Mesa; columna: ColumnaTabla }) {
  const { orden } = mesa.estado;
  const [asc, desc] = SENTIDOS[columna] ?? ["De la A a la Z", "De la Z a la A"];
  const actual = orden.find((o) => o.por === columna);
  const natural = EMPIEZA_DESC.has(columna);
  // Si ya ordena, cambia de sentido en su puesto: las demás columnas del orden se quedan.
  const poner = (desc: boolean) =>
    mesa.cambiar({
      orden: actual ? orden.map((o) => (o === actual ? { ...o, desc } : o)) : [{ por: columna, desc }],
    });
  return (
    <section aria-label="Ordenar">
      <OpcionMenu icono={<ArrowUp aria-hidden="true" />} puesta={actual?.desc === false} onClick={() => poner(false)}>
        {asc}
      </OpcionMenu>
      <OpcionMenu icono={<ArrowDown aria-hidden="true" />} puesta={actual?.desc === true} onClick={() => poner(true)}>
        {desc}
      </OpcionMenu>
      {!actual && (
        <OpcionMenu
          icono={<ListPlus aria-hidden="true" />}
          // Partido en dos líneas: cortado, lo que se perdería es el sentido.
          className="[&>span]:whitespace-normal"
          detalle={
            <Kbd aria-hidden="true" className="flex-none max-md:hidden">
              Mayús+clic
            </Kbd>
          }
          onClick={() => mesa.cambiar({ orden: [...orden, { por: columna, desc: natural }] })}
        >
          Y luego por {NOMBRE_COLUMNA[columna]}, {(natural ? desc : asc).replace(/^./, (letra) => letra.toLowerCase())}
        </OpcionMenu>
      )}
    </section>
  );
}

/** El editor del filtro de una columna: su lista de valores o su tramo. */
export function FiltroDeColumna({ mesa, columna }: { mesa: Mesa; columna: Columna }) {
  if (esDimension(columna)) return <ListaValores mesa={mesa} d={columna} />;
  return (
    <>
      {columna === "score" && (
        <p className="text-tf-meta text-muted-foreground px-2 pb-2">Encaje con tu perfil, de 0 a 100.</p>
      )}
      <EditorTramo mesa={mesa} m={columna} />
    </>
  );
}

/**
 * El menú de una columna: ordenar, filtrar, agrupar y ocultar. Con `soloFiltro`, solo el
 * filtro: es lo que abren los trozos del titular y «Añadir filtro».
 */
export function MenuColumna({
  mesa,
  columna,
  soloFiltro,
  ocultable,
}: {
  mesa: Mesa;
  columna: ColumnaTabla;
  soloFiltro?: boolean;
  ocultable: boolean;
}) {
  const { estado, cambiar, filtrar, cerrar } = mesa;
  // La columna «Licitación» filtra por el tipo de contrato, que es lo que lleva debajo del título.
  const filtro: Columna = columna === "titulo" ? "tipo" : columna;
  const agrupable = (GRUPOS as readonly string[]).includes(filtro) ? (filtro as AgruparPor) : null;

  return (
    <div>
      <div className="flex min-h-8 items-center justify-between gap-2 px-2">
        <h2 className="text-tf-body font-semibold">{NOMBRE_COLUMNA[soloFiltro ? filtro : columna]}</h2>
        {filtrada(estado.filtros, filtro) && (
          <Button size="xs" variant="link" onClick={() => filtrar(sinColumna(estado.filtros, filtro))}>
            Quitar el filtro
          </Button>
        )}
      </div>
      {!soloFiltro && (
        <>
          <Ordenar mesa={mesa} columna={columna} />
          <FileteMenu />
          {columna === "titulo" && (
            <h3 className="text-tf-meta text-muted-foreground px-2 pb-1">{NOMBRE_COLUMNA.tipo}</h3>
          )}
        </>
      )}
      <FiltroDeColumna mesa={mesa} columna={filtro} />
      {!soloFiltro && (agrupable || ocultable) && (
        <>
          <FileteMenu />
          {agrupable && (
            <OpcionMenu
              icono={<Rows3 aria-hidden="true" />}
              puesta={estado.grupo === agrupable}
              onClick={() => cambiar({ grupo: estado.grupo === agrupable ? null : agrupable })}
            >
              Agrupar por {NOMBRE_COLUMNA[filtro].toLowerCase()}
            </OpcionMenu>
          )}
          {ocultable && (
            <OpcionMenu
              icono={<EyeOff aria-hidden="true" />}
              onClick={() => {
                cerrar();
                cambiar({ columnas: estado.columnas.filter((c) => c !== columna) });
              }}
            >
              Ocultar la columna
            </OpcionMenu>
          )}
        </>
      )}
    </div>
  );
}
