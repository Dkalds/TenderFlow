"use client";

/**
 * El segmento por el que se miran las renovaciones: el ámbito de la barra más
 * los tres criterios que el ámbito no tiene (CPV, órgano y tipo de contrato).
 *
 * Son los criterios de una regla de Mi Watchlist, y por eso esta vista es el
 * destino del aviso «vencen contratos de tu segmento»: su enlace
 * (`Segmento.ruta` en `services/segmento_renovaciones.py`) usa estos mismos
 * parámetros. El camino contrario, de la vista a la regla, es `alertaDeSegmento`.
 */

import { useMemo } from "react";
import { useSearchParams } from "next/navigation";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { useFilters } from "@/lib/filters";
import { resolverCodigo } from "@/lib/procedimientos";
import { nombreTecnologia } from "@/lib/tecnologias";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";

/** Los que solo existen en esta vista. No los pinta la barra de ámbito: los pinta ella. */
const PROPIOS = [
  { clave: "cpv", rotulo: "CPV" },
  { clave: "organo", rotulo: "Órgano" },
  { clave: "tipo_contrato", rotulo: "Tipo de contrato" },
] as const;

export interface CriterioPropio {
  clave: (typeof PROPIOS)[number]["clave"];
  rotulo: string;
  valor: string;
}

/** Los filtros en vigor, en crudo: listas para lo que admite varios valores. */
export interface FiltrosSegmento {
  q: string;
  ccaas: readonly string[];
  tecnologias: readonly string[];
  provincias: readonly string[];
  procedimientos: readonly string[];
  importeMin: number | null;
  importeMax: number | null;
  cpv: string;
  organo: string;
  tipo_contrato: string;
}

/** Como los pide `GET /competitive/renovaciones` y su resumen. */
export function parametrosDeSegmento(f: FiltrosSegmento): Record<string, string> {
  const params: Record<string, string> = {
    q: f.q.trim(),
    ccaa: f.ccaas.join(","),
    tecnologia: f.tecnologias.join(","),
    provincia: f.provincias.join(","),
    procedimiento: f.procedimientos.join(","),
    min_importe: f.importeMin != null ? String(f.importeMin) : "",
    max_importe: f.importeMax != null ? String(f.importeMax) : "",
    cpv: f.cpv,
    organo: f.organo,
    tipo_contrato: f.tipo_contrato,
  };
  return Object.fromEntries(Object.entries(params).filter(([, valor]) => valor));
}

export interface AlertaDeSegmento {
  /** «Nueva regla» de Mi Watchlist con estos filtros, o `null` si no hay ninguno que guardar. */
  href: string | null;
  /** Lo que la vista filtra y una regla no sabe guardar, en palabras. */
  sinGuardar: string[];
}

/**
 * Lleva los filtros de la vista al alta de una regla, por el `?prefill=` que ya
 * usan la paleta y el Investigador. Una regla guarda un valor por dimensión: con
 * dos comunidades no se elige una en silencio, se dice que no cabe.
 */
export function alertaDeSegmento(
  f: FiltrosSegmento,
  etiquetaProcedimiento: (codigo: string) => string = (codigo) => codigo,
): AlertaDeSegmento {
  const prefill: Record<string, string> = {};
  const sinGuardar: string[] = [];
  const unico = (clave: string, valores: readonly string[], enPalabras: (valor: string) => string = String) => {
    if (valores.length === 1) prefill[clave] = valores[0];
    else if (valores.length > 1) sinGuardar.push(valores.map(enPalabras).join(" o "));
  };
  const texto = (clave: string, valor: string) => {
    if (valor.trim()) prefill[clave] = valor.trim();
  };
  texto("q", f.q);
  unico("tecnologia", f.tecnologias, (codigo) => nombreTecnologia(codigo) ?? codigo);
  unico("ccaa", f.ccaas);
  unico("provincia", f.provincias);
  unico("procedimiento", f.procedimientos, etiquetaProcedimiento);
  if (f.importeMin != null) prefill.importe_min = String(f.importeMin);
  if (f.importeMax != null) prefill.importe_max = String(f.importeMax);
  texto("cpv", f.cpv);
  texto("organo", f.organo);
  texto("tipo_contrato", f.tipo_contrato);
  return {
    href: Object.keys(prefill).length
      ? `/mi-watchlist?prefill=${encodeURIComponent(JSON.stringify(prefill))}`
      : null,
    sinGuardar,
  };
}

export function useSegmentoRenovaciones() {
  const searchParams = useSearchParams();
  const { q, ccaas, tecnologias, provincias, procedimientos, importeMin, importeMax, resetFilters } = useFilters();
  const cpv = searchParams?.get("cpv")?.trim() ?? "";
  const organo = searchParams?.get("organo")?.trim() ?? "";
  const tipoContrato = searchParams?.get("tipo_contrato")?.trim() ?? "";
  // El catálogo solo hace falta para poner nombre a un código.
  const { data: meta } = useMetaFilters(Boolean(tipoContrato) || procedimientos.length > 1);

  return useMemo(() => {
    const filtros: FiltrosSegmento = {
      q,
      ccaas,
      tecnologias,
      provincias,
      procedimientos,
      importeMin,
      importeMax,
      cpv,
      organo,
      tipo_contrato: tipoContrato,
    };
    const params = parametrosDeSegmento(filtros);
    const propios: CriterioPropio[] = PROPIOS.flatMap(({ clave, rotulo }) => {
      const valor = filtros[clave];
      if (!valor) return [];
      const enPalabras =
        clave === "tipo_contrato" ? (resolverCodigo(meta, "tipo_contrato", valor)?.etiqueta ?? valor) : valor;
      return [{ clave, rotulo, valor: enPalabras }];
    });
    const quitar = (claves: readonly string[]) => {
      const actuales = queryActual();
      for (const clave of claves) actuales.delete(clave);
      reemplazarQuery(actuales);
    };
    return {
      params,
      propios,
      hayFiltros: Object.keys(params).length > 0,
      filtraImporte: importeMin != null || importeMax != null,
      alerta: alertaDeSegmento(
        filtros,
        (codigo) => resolverCodigo(meta, "procedimiento", codigo)?.etiqueta ?? codigo,
      ),
      quitarPropio: (clave: CriterioPropio["clave"]) => quitar([clave]),
      quitarTodo: () => {
        quitar(PROPIOS.map(({ clave }) => clave));
        resetFilters();
      },
    };
  }, [
    q,
    ccaas,
    tecnologias,
    provincias,
    procedimientos,
    importeMin,
    importeMax,
    cpv,
    organo,
    tipoContrato,
    meta,
    resetFilters,
  ]);
}

export type SegmentoRenovaciones = ReturnType<typeof useSegmentoRenovaciones>;
