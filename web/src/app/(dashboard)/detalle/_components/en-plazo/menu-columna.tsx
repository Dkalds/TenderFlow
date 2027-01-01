"use client";

import type { ReactNode } from "react";
import { ArrowDown, ArrowUp, Check, EyeOff, ListPlus, Rows3 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/kbd";
import type { Plazo } from "@/lib/plazo-licitaciones";
import { cn } from "@/lib/utils";
import { ENTRADA } from "../../_lib/en-plazo/catalogo";
import { esDimension, filtrada, sinColumna, type Columna } from "../../_lib/en-plazo/filtros";
import { gruposDe } from "../../_lib/en-plazo/grupos";
import { empiezaDesc, type ColumnaTabla } from "../../_lib/en-plazo/orden";
import { enFrase, minuscula, NOMBRE_COLUMNA } from "../../_lib/en-plazo/titular";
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

/** Las fechas que entre las abiertas están por venir: lo reciente y lo antiguo no les dice nada. */
const POR_VENIR: Partial<Record<ColumnaTabla, string>> = { cierre: "cierra", inicio: "empieza", fin: "termina" };

/** Cómo se dicen los dos sentidos de cada columna: `[ascendente, descendente]`. */
function sentidosDe(columna: ColumnaTabla, plazo: Plazo): readonly [string, string] {
  const entrada = columna === "titulo" ? null : ENTRADA[columna];
  const cifras = entrada?.clase === "tramo" ? entrada.unidad !== "dia" : entrada?.cifras;
  if (cifras) return ["De menor a mayor", "De mayor a menor"];
  if (entrada?.clase !== "tramo") return ["De la A a la Z", "De la Z a la A"];
  const verbo = plazo === "abiertas" && POR_VENIR[columna];
  return verbo
    ? [`Primero lo que antes ${verbo}`, "Primero lo que más tarda"]
    : ["Primero lo más antiguo", "Primero lo más reciente"];
}

function Ordenar({ mesa, columna }: { mesa: Mesa; columna: ColumnaTabla }) {
  const { orden, plazo } = mesa.estado;
  const [asc, desc] = sentidosDe(columna, plazo);
  const actual = orden.find((o) => o.por === columna);
  const natural = empiezaDesc(columna, plazo);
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
          Y luego por {NOMBRE_COLUMNA[columna]}, {minuscula(natural ? desc : asc)}
        </OpcionMenu>
      )}
    </section>
  );
}

/** El editor del filtro de una columna: su lista de valores o su tramo. */
export function FiltroDeColumna({ mesa, columna }: { mesa: Mesa; columna: Columna }) {
  const { ayuda } = ENTRADA[columna];
  if (mesa.faltan.includes(columna)) {
    return (
      <p className="text-tf-body text-muted-foreground px-2 pb-2">
        No hemos podido cargar este dato.{" "}
        <Button size="xs" variant="link" className="px-0" onClick={mesa.reintentar}>
          Reintentar
        </Button>
      </p>
    );
  }
  return (
    <>
      {ayuda && <p className="text-tf-meta text-muted-foreground px-2 pb-2">{ayuda}</p>}
      {esDimension(columna) ? <ListaValores mesa={mesa} d={columna} /> : <EditorTramo mesa={mesa} m={columna} />}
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
  const agrupable = gruposDe(estado.plazo).find((grupo) => grupo === filtro);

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
              Agrupar por {enFrase(filtro)}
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
