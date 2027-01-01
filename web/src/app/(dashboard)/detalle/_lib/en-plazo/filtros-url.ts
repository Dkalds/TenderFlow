/** Cómo viajan en la URL los filtros de Licitaciones. Funciones puras, sin React. */
import { importeDeUrl } from "@/lib/filter-params";
import { DIMENSION, DIMENSIONES, MAGNITUD, MAGNITUDES, type Dimension, type Magnitud } from "./catalogo";
import { diaDeNumero, diaNumero, SIN_DATO, SIN_FILTROS, type Corte, type Filtros, type Tramo } from "./filtros";

const esDia = (m: Magnitud) => MAGNITUD[m].unidad === "dia";

/**
 * Cada columna viaja con su nombre. Los de las que ya existían (`tecnologia`, `ccaa`,
 * `importe_min`, `fecha_desde`…) son los del ámbito global: el filtro sigue puesto al ir al
 * Radar o al Mercado, y los enlaces que ya traían aquí siguen valiendo.
 */
export const paramsTramo = (m: Magnitud): readonly [string, string] =>
  MAGNITUD[m].params ?? (esDia(m) ? [`${m}_desde`, `${m}_hasta`] : [`${m}_min`, `${m}_max`]);
/** Lo excluido de una columna de valores y, en una de tramos, si se conserva lo que no trae el dato. */
const paramSin = (columna: Dimension | Magnitud) => `sin_${columna}`;
const separador = (d: Dimension) => DIMENSION[d].separador ?? ",";
/** Columnas en las que se eligió «sin dato»: va aparte porque el resto de la consola lee `ccaa` tal cual. */
const PARAM_VACIOS = "vacios";
/** El tope de `q` en la API: con uno más, la búsqueda entera se rechaza. */
export const MAX_TEXTO = 200;

export const PARAMETROS_FILTROS: readonly string[] = [
  "q",
  "etiqueta",
  ...DIMENSIONES.flatMap((d) => [d, paramSin(d)]),
  ...MAGNITUDES.flatMap((m) => [...paramsTramo(m), paramSin(m)]),
  PARAM_VACIOS,
];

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
      const [si, no] = [d, paramSin(d)].map((param) => {
        const valores = lista(param, separador(d));
        return d === "provincia" ? [...new Set(valores.map((v) => v.split("/")[0].trim()))] : valores;
      });
      if (vacios.includes(d)) si.push(SIN_DATO);
      return [d, si.length || no.length ? { si, no } : SIN_FILTROS.cortes[d]];
    }),
  ) as Record<Dimension, Corte>;
  const tramos = Object.fromEntries(
    MAGNITUDES.map((m): [Magnitud, Tramo] => {
      const [a, b] = paramsTramo(m);
      return [m, [leerMedida(m, leer(a)), leerMedida(m, leer(b))]];
    }),
  ) as Record<Magnitud, Tramo>;
  const etiqueta = leer("etiqueta") ?? "";
  return {
    q: (leer("q") ?? "").slice(0, MAX_TEXTO),
    etiqueta: /^\d+$/.test(etiqueta) ? etiqueta : "",
    cortes,
    tramos,
    conSinDato: MAGNITUDES.filter((m) => leer(paramSin(m)) === "1"),
  };
}

/** De los filtros a la URL: todos los parámetros, con `null` en los que se quitan. */
export function escribirFiltros(filtros: Filtros): Record<string, string | null> {
  const params: Record<string, string | null> = { q: filtros.q || null, etiqueta: filtros.etiqueta || null };
  for (const d of DIMENSIONES) {
    const { si, no } = filtros.cortes[d];
    params[d] = si.filter((v) => v !== SIN_DATO).join(separador(d)) || null;
    params[paramSin(d)] = no.join(separador(d)) || null;
  }
  for (const m of MAGNITUDES) {
    paramsTramo(m).forEach((param, i) => {
      const v = filtros.tramos[m][i];
      params[param] = v == null ? null : esDia(m) ? diaDeNumero(v) : String(v);
    });
    params[paramSin(m)] = filtros.conSinDato.includes(m) ? "1" : null;
  }
  params[PARAM_VACIOS] = DIMENSIONES.filter((d) => filtros.cortes[d].si.includes(SIN_DATO)).join(",") || null;
  return params;
}
