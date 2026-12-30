/**
 * Las conclusiones de las vistas de Mercado, cada una con su `null` cuando la
 * API no da para afirmarla. Ninguna calcula: eligen y redactan cifras servidas.
 */
import type { ReactNode } from "react";

import type { Schemas } from "@/lib/api-types";
import { fuenteOrigen } from "@/lib/fuentes";
import { formatCompactCurrency, formatNumber, formatPercent } from "@/lib/utils";

import { Dato } from "./titular-vista";

/**
 * «7,7» → «Las mismas fuentes publican un 8 % más de licitaciones que hace un año».
 *
 * El sujeto son las fuentes comparadas y no «el mercado»: las que entraron por
 * el camino (TED, plataformas agregadas) no cuentan. `detalleTiempo` las nombra.
 */
export function titularTiempo(variacion: number | null): ReactNode | null {
  if (variacion == null) return null;
  const redondeada = Math.round(Math.abs(variacion));
  if (redondeada === 0) return "Las mismas fuentes publican tantas licitaciones como hace un año";
  return (
    <>
      Las mismas fuentes publican un <Dato>{formatPercent(redondeada, 0)}</Dato> {variacion > 0 ? "más" : "menos"} de
      licitaciones que hace un año
    </>
  );
}

/** Con qué se compara: varias fuentes de la API pueden ser un mismo portal. */
export function detalleTiempo(fuentes: string[]): string {
  const portales = [...new Set(fuentes.map((f) => fuenteOrigen(f)?.corta ?? f))];
  return `Últimos 365 días frente a los 365 anteriores, solo con lo que ya se recogía entonces: ${new Intl.ListFormat("es").format(portales)}.`;
}

/** Las tres primeras son las que suma `concentracion_top3`: el orden es el de la API. */
export function titularGeografia(comunidades: Schemas["GeoEntry"][], concentracion: number | null): ReactNode | null {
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

/** Con una sola comunidad en el ámbito: su fila del reparto, dicha en una frase. */
export function titularComunidad(comunidad: Schemas["GeoEntry"] | undefined): ReactNode | null {
  if (!comunidad) return null;
  const { ccaa, count, pct, importe } = comunidad;
  return (
    <>
      {ccaa}: <Dato>{formatNumber(count)}</Dato> {count === 1 ? "licitación" : "licitaciones"}, el {formatPercent(pct)}{" "}
      del total{importe > 0 ? `, por ${formatCompactCurrency(importe)}` : null}
    </>
  );
}

export function titularVencimientos(vencen7d: number | undefined): ReactNode | null {
  if (vencen7d == null) return null;
  if (vencen7d === 0) return "Ninguna licitación cierra en los próximos 7 días";
  return (
    <>
      <Dato>{formatNumber(vencen7d)}</Dato> {vencen7d === 1 ? "licitación cierra" : "licitaciones cierran"} en los
      próximos 7 días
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

/** `nombre` es el oficial del catálogo; vacío, solo se puede citar el código. */
export function titularCpv(top: { cpv: string; importe_total: number } | undefined, nombre?: string): ReactNode | null {
  if (!top || top.importe_total <= 0) return null;
  const importe = <Dato>{formatCompactCurrency(top.importe_total)}</Dato>;
  return nombre ? (
    <>
      «{nombre}» (CPV {top.cpv}) es lo que más importe mueve: {importe}
    </>
  ) : (
    <>
      El CPV {top.cpv} es el que más importe mueve: {importe}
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
      <Dato>{formatNumber(n)}</Dato> {n === 1 ? "contrato vence" : "contratos vencen"} en los próximos {meses} meses
      {totales.importe_en_juego > 0 ? `: ${formatCompactCurrency(totales.importe_en_juego)} en juego` : null}
    </>
  );
}
