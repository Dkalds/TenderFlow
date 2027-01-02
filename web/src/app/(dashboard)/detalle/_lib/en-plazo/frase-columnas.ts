/**
 * Las columnas que una frase acota por su nombre: «con más de 3 lotes», «de hasta 2 años», «una sola
 * oferta», «baja de más del 20%», «con prórroga», «sin importe». Funciones puras, sin React.
 */
import type { Plazo } from "@/lib/plazo-licitaciones";
import { foldText } from "@/lib/utils";
import { aplica, DIMENSION, MAGNITUD } from "./catalogo";
import {
  conCorte,
  conSoloSinDato,
  conTramo,
  DIMENSIONES,
  esDimension,
  MAGNITUDES,
  SIN_DATO,
  type Columna,
  type Dimension,
  type Filtros,
  type Magnitud,
  type Tramo,
} from "./filtros";
import { COLA, NUMERO, numero, SUELO, TOPE, tramoDe } from "./frase-cifras";

/** Lee lo que case y lo tapa; con `false`, no era eso. */
export type Comer = (patron: string, leer: (niega: boolean, ...grupos: string[]) => boolean | void) => void;

const LIMITES = [`(${SUELO}) `, `(${TOPE}) `, "()"];
/** «De 2 a 5», «entre 2 y 5», «2-5». */
const HASTA = "(?: [ayo] | ?- ?)";
const OFERTAS = "(?:ofertas?|ofertantes?|licitador(?:es)?|competidor(?:es)?)";
/** «Garantía mínima de 3 años», «personas de más de 65 años», «cada 2 años»: no es lo que dura el contrato. */
const DE_OTRA_COSA =
  "(?:garantias?|prorrog(?:as?|ables?)|experiencia|antiguedad|vida util|edad|mayores|menores|(?:ninos|ninas)|jovenes|alumn[oa]s|personas|cada)" +
  // Con tope: «mínima de» se puede leer de dos maneras, y repetido se dobla cada vez.
  `(?: (?:de|a|entre|mas|menos|por encima|por debajo|a partir|adicional|total|${SUELO}|${TOPE})){0,4} `;
/** Tampoco «de 0 a 3 años» ni «3 años de edad». */
const DURA =
  `(?<!(?<![a-z])${DE_OTRA_COSA}|\\d(?: [ay] | ?- ?))` +
  "(?:(?:con |de )?(?:una? |la |el )?(?:duracion|(?:plazo de )?ejecucion) (?:de )?|(?:que )?dur[ae]n? |durante |de )?";
const MESES = "(mes(?:es)?|anos?)(?! (?:y medio|de (?:edad|garantia|experiencia|prorrogas?))(?![a-z]))";
/** Lo que dura cada prórroga, que no se filtra: «con prórroga de 1 año», «prorrogable otros 2 años». */
const SUYOS = `(?:otros? )?(?:${NUMERO} )?(?:mes(?:es)?|anos?)`;
const enMeses = (n: string, unidad: string) => numero(n) * (unidad.startsWith("a") ? 12 : 1);
const ADMITE =
  "(?:(?:con|que|sean?|son|tengan?|tienen?|admit[ae]n?|permit[ae]n?|preve(?:an?|n)?|contempl[ae]n?|llev[ae]n?|una?|" +
  "opcion(?: de| a)?|posibilidad de) )*";

/** Lo que puede ir detrás de una columna sin dato: «sin procedimiento abierto» habla de los abiertos. */
const Y_YA = "(?= *(?:$|[,;¬]|(?:y|e|o|u|ni|en|con|que|pero) ))";
/** De qué otra manera se dice que falta. */
const SIN_ELLA: Partial<Record<Columna, string>> = {
  importe: "presupuesto",
  cierre: "fecha de cierre|fecha limite",
  inicio: "fecha de inicio",
  fin: "fecha de fin",
  tecnologia: "tecnologia",
  adjudicatario: "adjudicar",
};

/** Un valor que se nombra, dentro o fuera. Manda la primera vez que se dice. */
export function conDicho(filtros: Filtros, d: Dimension, valor: string, fuera: boolean): Filtros {
  const { si, no } = filtros.cortes[d];
  if (si.includes(valor) || no.includes(valor)) return filtros;
  return conCorte(filtros, d, fuera ? { si, no: [...no, valor] } : { si: [...si, valor], no });
}

/** Los filtros con las columnas que se nombran. `comer` tapa lo que se lee. */
export function leerColumnas(comer: Comer, filtros: Filtros, plazo: Plazo): Filtros {
  let leidos = filtros;
  const acotar = (m: Magnitud, tramo: Tramo | false): boolean => {
    if (!tramo) return false;
    // «Más de 3 lotes y menos de 10»: cada límite, el suyo.
    const [desde, hasta] = leidos.tramos[m];
    leidos = conTramo(leidos, m, [tramo[0] ?? desde, tramo[1] ?? hasta]);
    return true;
  };
  const falta = (columna: Columna, nombre: string) => {
    if (!aplica(columna, plazo)) return;
    comer(`sin (?:${[nombre, SIN_ELLA[columna]].filter(Boolean).join("|")})${Y_YA}`, (niega) => {
      if (niega) return false;
      leidos = esDimension(columna) ? conDicho(leidos, columna, SIN_DATO, false) : conSoloSinDato(leidos, columna);
    });
  };
  /** «Entre 2 y 5 lotes», «más de 3 lotes», «3 lotes o más», «un solo lote», «lote único». */
  const contar = (m: Magnitud, cosa: string) => {
    // «Un solo lote» es también no dividirse, y las ofertas esperadas son una media: las que no pasan de una.
    const cuenta = (tramo: Tramo | false) => acotar(m, m !== "ofertas" && tramo && tramo[1] === 1 ? [null, 1] : tramo);
    comer(`(?:con |en )?(?:entre |de )?${NUMERO}${HASTA}${NUMERO} ${cosa}`, (niega, a, b) =>
      cuenta(!niega && [Math.min(numero(a), numero(b)), Math.max(numero(a), numero(b))]),
    );
    for (const conLimite of LIMITES) {
      comer(
        `(con |de |en )?${conLimite}${NUMERO}( sol[oa]| unic[oa])? ${cosa}${COLA}`,
        // «Suministro de un lote de mobiliario» no cuenta lotes: «un solo lote» y «con un lote», sí.
        (niega, con, limite, n, solo, cola) => {
          const articulo = /^un/.test(n) && !limite && !solo && con !== "con ";
          return cuenta(!articulo && tramoDe(numero(n), { niega, limite, cola }, 1));
        },
      );
    }
    comer(`(?:con |en |de )?(?:unic[oa] ${cosa}|${cosa} unic[oa])`, (niega) => cuenta(!niega && [1, 1]));
  };

  // Antes que «prórroga» y «acuerdo marco», que también están en «sin dato de prórroga».
  for (const d of DIMENSIONES) falta(d, foldText(DIMENSION[d].sinDato).replace(/^sin /, ""));

  contar("lotes", "lotes?");
  comer("(?:divi(?:d[a-z]+|sion|sibles?) )?((?:con|en|por|ten(?:er|gan?)|tienen?|varios) )*lotes", (niega, lleva) => {
    const primero = lleva === "varios " ? 2 : 1;
    return acotar("lotes", niega ? [null, primero - 1] : lleva ? [primero, null] : false);
  });

  const ofertas = plazo === "abiertas" ? "esperadas" : "ofertas";
  contar("esperadas", `${OFERTAS} esperad[ao]s?`);
  contar(ofertas, OFERTAS);
  comer(OFERTAS, (niega) => acotar("ofertas", niega && plazo !== "abiertas" && [null, 0]));
  // Las mismas cifras que en una alerta (`services/regla_de_frase.py`), que negada no la sabe guardar.
  comer("(?:con |de )?(?:muy )?(poca )?competencia", (niega, poca) =>
    acotar(ofertas, poca ? (niega ? [3, null] : [null, 2]) : niega && [null, 1]),
  );

  comer(`${DURA}(?:entre )?${NUMERO}${HASTA}${NUMERO} ${MESES}(?: de duracion)?`, (niega, a, b, unidad) =>
    // «Escuelas de 0 a 3 años» es la edad.
    acotar("duracion", !niega && numero(a) > 0 && [enMeses(a, unidad), enMeses(b, unidad)]),
  );
  const PCT = `(?:un |el )?${NUMERO} ?(?:%|por ciento)`;
  const CUAL = "(?:( esperada| estimada| real)(?: central)?)?";
  const baja = (cual = plazo === "abiertas" ? " estimada" : " real"): Magnitud =>
    cual === " real" ? "baja_real" : "baja";
  for (const conLimite of LIMITES) {
    comer(`${DURA}${conLimite}${NUMERO} ${MESES}${COLA}(?: de duracion)?`, (niega, limite, n, unidad, cola) =>
      // Las hay de 24,5 meses: «más de 2 años» empieza justo después de los 24.
      acotar("duracion", tramoDe(enMeses(n, unidad), { niega, limite, cola }, 0.01)),
    );
    comer(`(?:con |de )?(?:una )?bajas?${CUAL}(?: del?)? ${conLimite}${PCT}${COLA}`, (niega, cual, limite, n, cola) =>
      acotar(baja(cual), tramoDe(numero(n), { niega, limite, cola })),
    );
    comer(`(?:con )?${conLimite}${PCT}${COLA} de baja${CUAL}`, (niega, limite, n, cola, cual) =>
      acotar(baja(cual), tramoDe(numero(n), { niega, limite, cola })),
    );
  }

  // Los 2 años de «sin prórroga 2 años» no son de la prórroga, que no la hay.
  for (const suyos of ["", `(?: (?:(?:de|por|hasta) )*${SUYOS})?`]) {
    comer(`${ADMITE}(?:${SUYOS} de )?prorrog(?:as?|ables?)${suyos}`, (niega) => {
      if (!suyos && !niega) return false;
      leidos = conDicho(leidos, "prorroga", niega ? "no" : "si", false);
    });
  }
  for (const [nombre, valor] of [
    ["acuerdos? marco", "marco"],
    ["(?:sistemas? dinamicos?(?: de (?:adquisicion|contratacion)|(?! de ))|sda)", "sda"],
  ]) {
    comer(`(?:con |de |por )?(?:una? |el |los )?(basad[oa]s? en (?:una? |el )?)?${nombre}`, (niega, basado) => {
      leidos = conDicho(leidos, "sistema", basado ? `basado_${valor}` : valor, niega);
    });
  }

  // Después de las cifras, que «sin lotes» son las que no se dividen. Y «importe con IVA», antes que «importe».
  for (const m of MAGNITUDES.toReversed()) falta(m, `(?:dato de )?${foldText(MAGNITUD[m].nombre)}`);
  return leidos;
}
