/**
 * Las conclusiones de las vistas de Mercado, cada una con su `null` cuando la
 * API no da para afirmarla. Ninguna calcula: eligen y redactan cifras servidas.
 */
import type { ReactNode } from "react";

import type { Schemas } from "@/lib/api-types";
import { formatCompactCurrency, formatNumber, formatPercent } from "@/lib/utils";

import { Dato } from "./titular-vista";

/**
 * «36,6» → «TenderFlow recoge un 37 % más de licitaciones que hace un año».
 *
 * El sujeto es TenderFlow y no el mercado: la variación cuenta también las
 * fuentes que se añadieron por el camino (TED, plataformas agregadas), así que
 * no se puede leer como «se licita más».
 */
export function titularTiempo(variacion: number | null): ReactNode | null {
  if (variacion == null) return null;
  const redondeada = Math.round(Math.abs(variacion));
  if (redondeada === 0) return "TenderFlow recoge las mismas licitaciones que hace un año";
  return (
    <>
      TenderFlow recoge un <Dato>{formatPercent(redondeada, 0)}</Dato> {variacion > 0 ? "más" : "menos"} de
      licitaciones que hace un año
    </>
  );
}

/** Las tres primeras son las que suma `concentracion_top3`: el orden es el de la API. */
export function titularGeografia(
  comunidades: Schemas["GeoEntry"][],
  concentracion: number | null,
): ReactNode | null {
  if (concentracion == null || comunidades.length < 4) return null;
  const [primera, segunda, tercera] = comunidades;
  return (
    <>
      {/* «y Islas Baleares» no: ante el sonido «i», «e». */}
      {primera.ccaa}, {segunda.ccaa} {/^h?[ií]/i.test(tercera.ccaa) ? "e" : "y"} {tercera.ccaa} concentran el{" "}
      <Dato>{formatPercent(concentracion, 0)}</Dato> de las licitaciones
    </>
  );
}

export function titularVencimientos(vencen7d: number | undefined): ReactNode | null {
  if (vencen7d == null) return null;
  if (vencen7d === 0) return "Ninguna licitación cierra en los próximos 7 días";
  return (
    <>
      <Dato>{formatNumber(vencen7d)}</Dato>{" "}
      {vencen7d === 1 ? "licitación cierra" : "licitaciones cierran"} en los próximos 7 días
    </>
  );
}

export function titularTecnologias(data: Schemas["TecnologiasResult"] | undefined): ReactNode | null {
  if (!data?.tecnologia_lider || !data.lider_count || !data.total) return null;
  return (
    <>
      {data.tecnologia_lider} es la tecnología que más se detecta: <Dato>{formatNumber(data.lider_count)}</Dato> de{" "}
      {formatNumber(data.total)} licitaciones
    </>
  );
}

export function titularCpv(top: { cpv: string; importe_total: number } | undefined): ReactNode | null {
  if (!top || top.importe_total <= 0) return null;
  return (
    <>
      El CPV {top.cpv} es el que más importe mueve: <Dato>{formatCompactCurrency(top.importe_total)}</Dato>
    </>
  );
}

export function titularRenovaciones(
  totales: { contratos_venciendo: number; importe_en_juego: number } | null | undefined,
  meses: string,
): ReactNode | null {
  if (!totales) return null;
  const n = totales.contratos_venciendo;
  if (n === 0) return `Ningún contrato vence en los próximos ${meses} meses`;
  return (
    <>
      <Dato>{formatNumber(n)}</Dato> {n === 1 ? "contrato vence" : "contratos vencen"} en los próximos {meses}{" "}
      meses
      {totales.importe_en_juego > 0 ? `: ${formatCompactCurrency(totales.importe_en_juego)} en juego` : null}
    </>
  );
}
