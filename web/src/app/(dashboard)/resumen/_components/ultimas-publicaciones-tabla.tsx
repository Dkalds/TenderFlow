"use client";

import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Badge } from "@/components/ui/badge";
import { IndicadorOrden } from "@/components/ui/indicador-orden";
import { Pista } from "@/components/ui/pista";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { CABECERA_COLUMNA } from "@/components/ui/table";
import { CHART_SERIES } from "@/lib/chart-colors";
import { estadoLabel } from "@/lib/estados";
import { fuenteOrigen } from "@/lib/fuentes";
import { EMPTY, cn, formatCompactCurrency, formatCurrency, formatFechaExpediente } from "@/lib/utils";
import { DiasPlazo } from "../../detalle/_components/detalle-celdas";
import { esNueva, type TimelineItem } from "./types";
import {
  COLUMNAS,
  anchoImporte,
  fechaPublicacionCorta,
  plazoAbierto,
  type DireccionOrden,
} from "./ultimas-publicaciones-data";

/** Punto de «nueva desde tu última visita», con su texto para el lector. */
function PuntoNueva({ nueva }: { nueva: boolean }) {
  if (!nueva) return <span className="h-1.5 w-1.5 flex-none" aria-hidden="true" />;
  return (
    <>
      <span className="bg-primary h-1.5 w-1.5 flex-none rounded-full" aria-hidden="true" />
      <span className="sr-only">Nueva desde tu última visita.</span>
    </>
  );
}

/**
 * Barra del importe. SVG con atributos y no un ancho en un estilo en línea: el
 * ancho cambia por fila, y `style-src` no lleva `'unsafe-inline'`: un estilo en
 * línea pintado en servidor se bloquearía (C2.8, scripts/check_inline_styles.py).
 */
function BarraImporte({ importe }: { importe: number | null }) {
  const ancho = anchoImporte(importe);
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 100 4"
      preserveAspectRatio="none"
      className="h-1 w-12 flex-none overflow-hidden rounded-full"
    >
      <rect width="100" height="4" className="fill-divider-subtle" />
      {ancho > 0 && <rect width={ancho} height="4" fill={CHART_SERIES[0]} />}
    </svg>
  );
}

/** La chapa del estado, solo cuando cambia algo: «Publicada» es lo normal en esta lista. */
function EstadoSiCambia({ estado }: { estado: string | null | undefined }) {
  if (!estado || estadoLabel(estado) === "Publicada") return null;
  return <StatusBadge value={estado} kind="estado" className="text-tf-micro h-5 flex-none px-1.5" />;
}

/** La fecha límite y, si aún admite oferta, los días que quedan. */
function CeldaCierre({ item, ahora }: { item: TimelineItem; ahora: Date }) {
  if (!item.fecha_limite) return EMPTY;
  const plazo = plazoAbierto(item, ahora);
  return (
    <>
      {formatFechaExpediente(item.fecha_limite)}
      {plazo && <DiasPlazo plazo={plazo} corto className="ml-2" />}
    </>
  );
}

function CeldaOrigen({ fuente }: { fuente: string | null | undefined }) {
  const origen = fuenteOrigen(fuente);
  if (!origen) return <span className="text-tf-micro text-muted-foreground">{EMPTY}</span>;
  return (
    <Pista contenido={origen.nombre}>
      <Badge variant="outline" size="sm" className="text-muted-foreground font-medium">
        {origen.corta}
      </Badge>
    </Pista>
  );
}

export function TablaPublicaciones({
  filas,
  cargando,
  clave,
  direccion,
  onOrdenar,
  corteNovedades,
  ahora,
}: {
  filas: TimelineItem[];
  cargando: boolean;
  clave: keyof TimelineItem;
  direccion: DireccionOrden;
  onOrdenar: (clave: keyof TimelineItem) => void;
  corteNovedades: string | null;
  ahora: Date;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[1040px] table-fixed border-collapse">
        <colgroup>
          {COLUMNAS.map((columna) => (
            <col key={columna.key} className={columna.ancho} />
          ))}
        </colgroup>
        <thead>
          <tr className="border-divider border-b">
            {COLUMNAS.map((columna) => {
              const activa = clave === columna.key;
              return (
                <th
                  key={columna.key}
                  scope="col"
                  aria-sort={activa ? (direccion === "asc" ? "ascending" : "descending") : "none"}
                  className={cn("pb-2", columna.align === "right" ? "pr-4 text-right" : "text-left")}
                >
                  <button
                    type="button"
                    onClick={() => onOrdenar(columna.key)}
                    className={cn(
                      CABECERA_COLUMNA,
                      "group hover:text-foreground inline-flex items-center gap-1 rounded-sm px-1 py-0.5 transition-colors",
                      activa && "text-foreground",
                    )}
                  >
                    {columna.label}
                    <IndicadorOrden direccion={activa ? direccion : false} />
                  </button>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {cargando
            ? Array.from({ length: 6 }, (_, index) => (
                <tr key={index}>
                  <td colSpan={COLUMNAS.length} className="py-1.5">
                    <Skeleton className="h-5 w-full rounded-sm" />
                  </td>
                </tr>
              ))
            : filas.map((item) => (
                <tr
                  key={item.id_externo}
                  className="border-divider-subtle hover:bg-primary-hover border-b transition-colors"
                >
                  <td className="px-1 py-2">
                    <EnlaceFicha
                      idExterno={item.id_externo}
                      className="text-tf-body flex min-w-0 items-center gap-2 font-medium hover:underline"
                    >
                      <PuntoNueva nueva={esNueva(item.fecha_publicacion, corteNovedades)} />
                      <span className="min-w-0 truncate">
                        <TituloLicitacion titulo={item.titulo} unaLinea="siempre" />
                      </span>
                      <EstadoSiCambia estado={item.estado} />
                    </EnlaceFicha>
                  </td>
                  <td className="text-tf-meta text-muted-foreground truncate px-1">
                    {item.organo_contratacion ?? EMPTY}
                  </td>
                  <td className="text-tf-meta text-muted-foreground truncate px-1">{item.ccaa ?? EMPTY}</td>
                  <td className="text-tf-meta text-muted-foreground truncate px-1">{item.tipo_contrato ?? EMPTY}</td>
                  <td className="pr-5 pl-1">
                    <span className="flex items-center justify-end gap-2">
                      <BarraImporte importe={item.importe} />
                      <span className="tf-tnum text-tf-meta font-semibold whitespace-nowrap">
                        {formatCurrency(item.importe)}
                      </span>
                    </span>
                  </td>
                  <td className="tf-tnum text-tf-meta text-muted-foreground px-1 whitespace-nowrap">
                    {fechaPublicacionCorta(item.fecha_publicacion, ahora)}
                  </td>
                  <td className="tf-tnum text-tf-meta text-muted-foreground px-1 whitespace-nowrap">
                    <CeldaCierre item={item} ahora={ahora} />
                  </td>
                  <td className="px-1">
                    <CeldaOrigen fuente={item.fuente} />
                  </td>
                </tr>
              ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * La misma lista en un teléfono: una ficha por publicación, sin las siete
 * columnas que obligaban a desplazar la tabla en horizontal.
 */
export function ListaPublicacionesMovil({
  filas,
  corteNovedades,
  ahora,
}: {
  filas: TimelineItem[];
  corteNovedades: string | null;
  ahora: Date;
}) {
  return (
    <ul className="flex flex-col">
      {filas.map((item) => {
        const origen = fuenteOrigen(item.fuente);
        const plazo = plazoAbierto(item, ahora);
        return (
          <li key={item.id_externo} className="border-divider-subtle border-b last:border-b-0">
            <EnlaceFicha
              idExterno={item.id_externo}
              className="active:bg-primary-selected flex min-h-11 flex-col justify-center gap-1 py-2 transition-colors active:duration-0"
            >
              <span className="flex items-center gap-2">
                <PuntoNueva nueva={esNueva(item.fecha_publicacion, corteNovedades)} />
                <span className="text-tf-body min-w-0 flex-1 truncate font-medium">
                  <TituloLicitacion titulo={item.titulo} unaLinea="siempre" />
                </span>
                <span className="tf-tnum text-tf-body flex-none font-semibold">
                  {formatCompactCurrency(item.importe)}
                </span>
              </span>
              <span className="flex items-center gap-2 pl-3.5">
                <span className="text-tf-micro text-muted-foreground min-w-0 flex-1 truncate">
                  {[item.organo_contratacion, fechaPublicacionCorta(item.fecha_publicacion, ahora), origen?.corta]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
                <EstadoSiCambia estado={item.estado} />
                {plazo && <DiasPlazo plazo={plazo} corto={false} className="tf-tnum flex-none" />}
              </span>
            </EnlaceFicha>
          </li>
        );
      })}
    </ul>
  );
}
