"use client";

import { Aviso } from "@/components/console/panel";
import { Comparator } from "@/components/comparator";
import { useFichasLicitacion } from "@/hooks/use-licitacion";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import type { LicitacionDetail as FichaApi } from "@/lib/api-types";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import type { Licitacion } from "../_lib/en-plazo/filtros";

/**
 * El comparador de las filas seleccionadas, con la **ficha** de cada una.
 *
 * La lista no trae la descripción ni el enlace al anuncio, así que pide
 * `GET /licitaciones/{id}` por expediente con la misma clave que el inspector —lo ya
 * abierto no se vuelve a pedir— y, mientras llega o si falla, la columna se queda con
 * lo de la lista y la línea de arriba lo dice. La puntuación sigue saliendo de la fila:
 * la ficha no la trae.
 */
export function DetalleComparador({ filas, onClose }: { filas: readonly Licitacion[]; onClose: () => void }) {
  const catalogo = useMetaFilters().data;
  const fichas = useFichasLicitacion(filas.map((row) => row.id_externo));

  const items: LicitacionDetail[] = filas.map((row, indice) => {
    const ficha = fichas[indice]?.data;
    return { ...(ficha ? desdeFicha(ficha) : desdeListado(row)), score: row.score ?? undefined, band: row.band };
  });
  const pendientes = fichas.filter((consulta) => consulta.isPending).length;
  const fallidas = filas
    .filter((_row, indice) => fichas[indice]?.isError)
    .map((row) => row.expediente ?? row.id_externo);

  return (
    <Comparator
      items={items}
      catalogo={catalogo}
      onClose={onClose}
      aviso={
        pendientes > 0 || fallidas.length > 0 ? (
          <Aviso tone={fallidas.length > 0 ? "warning" : "info"} className="mb-3">
            {fallidas.length > 0
              ? `No se pudo cargar la ficha de ${fallidas.join(", ")}: sus campos de ficha salen vacíos.`
              : `Cargando la ficha de ${pendientes} ${pendientes === 1 ? "expediente" : "expedientes"}…`}
          </Aviso>
        ) : undefined
      }
    />
  );
}

/** La ficha de la API en la forma del comparador; lo que no publica, `null`. */
function desdeFicha(f: FichaApi): LicitacionDetail {
  return {
    id_externo: f.id_externo,
    expediente: f.expediente ?? null,
    titulo: f.titulo,
    organo_contratacion: f.organo_contratacion ?? null,
    importe: f.importe ?? null,
    estado: f.estado ?? null,
    fecha_publicacion: f.fecha_publicacion ?? null,
    ccaa: f.ccaa ?? null,
    cpv: f.cpv ?? null,
    url: f.url ?? null,
    fuente: f.fuente ?? null,
    tecnologia: f.tecnologia ?? null,
    tipo_contrato: f.tipo_contrato ?? null,
    provincia: f.provincia ?? null,
    fecha_limite: f.fecha_limite ?? null,
    fecha_inicio: f.fecha_inicio ?? null,
    fecha_fin: f.fecha_fin ?? null,
    descripcion: f.descripcion ?? null,
  };
}

/** Mientras llega la ficha, o si falla: lo que la lista sí trae, y `null` lo demás. */
function desdeListado(row: Licitacion): LicitacionDetail {
  return {
    id_externo: row.id_externo,
    expediente: row.expediente ?? null,
    titulo: row.titulo,
    organo_contratacion: row.organo_contratacion ?? null,
    importe: row.importe ?? null,
    estado: row.estado ?? null,
    fecha_publicacion: row.fecha_publicacion ?? null,
    ccaa: row.ccaa ?? null,
    cpv: null,
    url: null,
    fuente: null,
    tecnologia: row.tecnologia ?? null,
    tipo_contrato: row.tipo_contrato ?? null,
    provincia: row.provincia ?? null,
    fecha_limite: row.fecha_limite ?? null,
    fecha_inicio: row.fecha_inicio ?? null,
    fecha_fin: row.fecha_fin ?? null,
    descripcion: null,
  };
}
