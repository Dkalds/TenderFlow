/** Cómo viajan en la URL los filtros de Licitaciones. Funciones puras, sin React. */
import { importeDeUrl } from "@/lib/filter-params";
import {
  diaDeNumero,
  diaNumero,
  DIMENSIONES,
  MAGNITUDES,
  SIN_DATO,
  SIN_FILTROS,
  type Corte,
  type Dimension,
  type Filtros,
  type Magnitud,
  type Tramo,
} from "./filtros";

/**
 * Los que ya existían (`tecnologia`, `ccaa`, `importe_min`, `fecha_desde`…) son los
 * del ámbito global: el filtro sigue puesto al ir al Radar o al Mercado, y los
 * enlaces que ya traían aquí siguen valiendo. Los demás son de esta pantalla.
 */
const PARAM_TRAMO: Record<Magnitud, readonly [string, string]> = {
  importe: ["importe_min", "importe_max"],
  cierre: ["cierre_desde", "cierre_hasta"],
  score: ["score_min", "score_max"],
  publicacion: ["fecha_desde", "fecha_hasta"],
};
const paramFuera = (d: Dimension) => `sin_${d}`;
/** Un órgano lleva comas en el nombre («Correos y Telégrafos, S.A.»). */
const separador = (d: Dimension) => (d === "organo" ? "|" : ",");
/** Columnas en las que se eligió «sin dato»: va aparte porque el resto de la consola lee `ccaa` tal cual. */
const PARAM_VACIOS = "vacios";
const PARAM_SIN_IMPORTE = "sin_importe";
/** El tope de `q` en la API: con uno más, la búsqueda entera se rechaza. */
export const MAX_TEXTO = 200;

export const PARAMETROS_FILTROS: readonly string[] = [
  "q",
  "etiqueta",
  ...DIMENSIONES.flatMap((d) => [d, paramFuera(d)]),
  ...MAGNITUDES.flatMap((m) => PARAM_TRAMO[m]),
  PARAM_VACIOS,
  PARAM_SIN_IMPORTE,
];

const esDia = (m: Magnitud) => m === "cierre" || m === "publicacion";

function leerMedida(m: Magnitud, texto: string | null | undefined): number | null {
  return esDia(m) ? diaNumero(texto) : importeDeUrl(texto);
}

/** De la URL a los filtros. Lo que no se entiende se ignora, como en el resto del ámbito. */
export function leerFiltros(leer: (param: string) => string | null | undefined): Filtros {
  const lista = (param: string, sep: string) => [...new Set((leer(param) ?? "").split(sep).filter(Boolean))];
  const vacios = lista(PARAM_VACIOS, ",");
  const cortes = Object.fromEntries(
    DIMENSIONES.map((d): [Dimension, Corte] => {
      // Los enlaces y las vistas de antes traen la provincia como la escribía la fuente: «Valencia/València».
      const [si, no] = [d, paramFuera(d)].map((param) => {
        const valores = lista(param, separador(d));
        return d === "provincia" ? [...new Set(valores.map((v) => v.split("/")[0].trim()))] : valores;
      });
      if (vacios.includes(d)) si.push(SIN_DATO);
      return [d, si.length || no.length ? { si, no } : SIN_FILTROS.cortes[d]];
    }),
  ) as Record<Dimension, Corte>;
  const tramos = Object.fromEntries(
    MAGNITUDES.map((m): [Magnitud, Tramo] => {
      const [a, b] = PARAM_TRAMO[m];
      return [m, [leerMedida(m, leer(a)), leerMedida(m, leer(b))]];
    }),
  ) as Record<Magnitud, Tramo>;
  const etiqueta = leer("etiqueta") ?? "";
  return {
    q: (leer("q") ?? "").slice(0, MAX_TEXTO),
    etiqueta: /^\d+$/.test(etiqueta) ? etiqueta : "",
    cortes,
    tramos,
    conSinImporte: leer(PARAM_SIN_IMPORTE) === "1",
  };
}

/** De los filtros a la URL: todos los parámetros, con `null` en los que se quitan. */
export function escribirFiltros(filtros: Filtros): Record<string, string | null> {
  const params: Record<string, string | null> = { q: filtros.q || null, etiqueta: filtros.etiqueta || null };
  for (const d of DIMENSIONES) {
    const { si, no } = filtros.cortes[d];
    params[d] = si.filter((v) => v !== SIN_DATO).join(separador(d)) || null;
    params[paramFuera(d)] = no.join(separador(d)) || null;
  }
  for (const m of MAGNITUDES) {
    PARAM_TRAMO[m].forEach((param, i) => {
      const v = filtros.tramos[m][i];
      params[param] = v == null ? null : esDia(m) ? diaDeNumero(v) : String(v);
    });
  }
  params[PARAM_VACIOS] = DIMENSIONES.filter((d) => filtros.cortes[d].si.includes(SIN_DATO)).join(",") || null;
  params[PARAM_SIN_IMPORTE] = filtros.conSinImporte ? "1" : null;
  return params;
}
