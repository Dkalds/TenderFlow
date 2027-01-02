"use client";

import { EllipsisVertical, ListFilter } from "lucide-react";
import { Checkbox } from "@/components/ui/checkbox";
import { IndicadorOrden } from "@/components/ui/indicador-orden";
import { Skeleton } from "@/components/ui/skeleton";
import { MARCO } from "@/components/layout/marco";
import { cn } from "@/lib/utils";
import { ENTRADA, esCifra } from "../../_lib/en-plazo/catalogo";
import { esDimension, filtrada, type Columna, type Fila } from "../../_lib/en-plazo/filtros";
import { alPulsar, type ColumnaTabla } from "../../_lib/en-plazo/orden";
import { NOMBRE_COLUMNA } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";
import { PerfilTramo } from "./perfil-tramo";
import { PerfilValores } from "./perfil-valores";

function Titulo({
  mesa,
  columna,
  ultima,
  fuera,
}: {
  mesa: Mesa;
  columna: ColumnaTabla;
  ultima: boolean;
  fuera: boolean;
}) {
  const { estado, cambiar, abrir, emergente } = mesa;
  const { orden, plazo } = estado;
  const puesto = orden.findIndex((o) => o.por === columna);
  const direccion = puesto < 0 ? null : orden[puesto].desc ? "desc" : "asc";
  const nombre = NOMBRE_COLUMNA[columna];
  // «Licitación» filtra por el tipo de contrato, que es lo que lleva debajo del título.
  const conFiltro = filtrada(estado.filtros, columna === "titulo" ? "tipo" : columna);
  const abierto = emergente?.contenido.tipo === "columna" && emergente.contenido.columna === columna;
  const Icono = conFiltro ? ListFilter : EllipsisVertical;
  return (
    <th
      scope="col"
      // Solo la primera del orden: `aria-sort` no sabe decir «y luego por».
      aria-sort={puesto === 0 ? (direccion === "desc" ? "descending" : "ascending") : undefined}
      className={cn(
        "bg-rail sticky top-0 z-10 h-9 px-2 text-left font-normal",
        columna === "titulo" && "group-data-desplazada/caja:left-22 group-data-desplazada/caja:z-20",
        ultima && "pr-6",
        fuera && "max-lg:hidden",
      )}
    >
      <div className={cn("flex items-center gap-0.5", esCifra(columna) && "flex-row-reverse")}>
        <button
          type="button"
          onClick={({ shiftKey, metaKey, ctrlKey }) =>
            cambiar({ orden: alPulsar(orden, columna, shiftKey || metaKey || ctrlKey, plazo) })
          }
          className={cn(
            "group text-tf-meta hover:text-foreground flex h-6 min-w-0 items-center gap-1 rounded-sm px-1 font-medium transition-colors",
            direccion ? "text-foreground" : "text-rail-muted",
            // Sale solo por su lado: por el otro pisaría el botón del menú.
            esCifra(columna) ? "-mr-1 flex-row-reverse" : "-ml-1",
          )}
        >
          <span className="truncate">{(columna !== "titulo" && ENTRADA[columna].corto) || nombre}</span>
          <IndicadorOrden direccion={direccion} />
          {orden.length > 1 && puesto >= 0 && <span className="tf-tnum text-tf-micro">{puesto + 1}</span>}
        </button>
        <button
          type="button"
          aria-label={`Menú de ${nombre}${conFiltro ? ", con filtro" : ""}`}
          aria-haspopup="dialog"
          aria-expanded={abierto}
          onClick={(event) => abrir(event.currentTarget, { tipo: "columna", columna })}
          className={cn(
            "tf-pressable hover:bg-foreground/10 grid h-6 w-6 flex-none place-items-center rounded-sm",
            conFiltro ? "text-orilla" : "text-rail-muted hover:text-foreground",
            abierto && "bg-foreground/10",
          )}
        >
          <Icono aria-hidden="true" className="h-3.5 w-3.5" />
        </button>
      </div>
    </th>
  );
}

/**
 * La cabecera de la tabla, sobre el marco: el nombre de cada columna, que ordena, su
 * menú, y debajo el reparto de sus valores, que filtra. Los nombres se quedan a la vista
 * al desplazar; el reparto no, para no comerse filas.
 */
export function Cabecera({
  mesa,
  columnas,
  fuera,
  perfiles,
  abierta,
  marcadas,
  onMarcarTodas,
}: {
  mesa: Mesa;
  columnas: readonly Columna[];
  /** Las que no caben en una tableta; ahí tampoco hay repartos. */
  fuera: readonly Columna[];
  perfiles: boolean;
  /** La licitación de la ficha: su sitio en cada reparto. */
  abierta: Fila | undefined;
  marcadas: boolean;
  onMarcarTodas: () => void;
}) {
  const todas: readonly ColumnaTabla[] = ["titulo", ...columnas];
  return (
    <thead className={MARCO}>
      <tr>
        <th
          scope="col"
          className="bg-rail sticky top-0 z-10 h-9 pl-6 text-left group-data-desplazada/caja:left-0 group-data-desplazada/caja:z-20"
        >
          <Checkbox
            className="relative block h-3.5 w-3.5 after:absolute after:-inset-1.5 after:content-['']"
            aria-label="Seleccionar todas las que se ven"
            checked={marcadas}
            onCheckedChange={onMarcarTodas}
          />
        </th>
        {todas.map((columna, i) => (
          <Titulo
            key={columna}
            mesa={mesa}
            columna={columna}
            ultima={i === todas.length - 1}
            fuera={columna !== "titulo" && fuera.includes(columna)}
          />
        ))}
      </tr>
      {perfiles && (
        <tr className="align-top max-[1100px]:hidden">
          {todas.map((columna, i) => (
            <td
              key={columna}
              // El reparto de «Licitación» empieza donde el título: a la derecha de las casillas.
              colSpan={i === 0 ? 2 : 1}
              className={cn(
                "bg-rail px-2 pt-1 pb-2.5",
                i === 0 &&
                  "pl-24 group-data-desplazada/caja:sticky group-data-desplazada/caja:left-0 group-data-desplazada/caja:z-[1]",
                i === todas.length - 1 && "pr-6",
              )}
            >
              {/* Sin los datos no hay cuentas que dar: el hueco mide lo que medirá el reparto. */}
              {mesa.cargando ? (
                <Skeleton className="bg-rail-hover h-24" />
              ) : columna === "titulo" ? (
                <div className="max-w-64">
                  <PerfilValores mesa={mesa} d="tipo" />
                </div>
              ) : mesa.faltan.includes(columna) ? null : esDimension(columna) ? (
                <PerfilValores mesa={mesa} d={columna} />
              ) : (
                <PerfilTramo mesa={mesa} m={columna} marca={abierta?.medidas[columna]} />
              )}
            </td>
          ))}
        </tr>
      )}
    </thead>
  );
}
