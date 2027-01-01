/** Las fechas de una frase: «que cierren antes del 20 de enero», «adjudicadas en 2025». Funciones puras, sin React. */
import type { Plazo } from "@/lib/plazo-licitaciones";
import { DIA_SEMANA, diaDeLaSemana, diaDelMes, finDeSemana, MES, numeroMes, primerDiaDeMes } from "./calendario";
import { diaDeNumero, type Tramo } from "./filtros";

type Fecha = "publicacion" | "cierre" | "adjudicacion";

/** De qué fecha se habla cuando la frase lo dice: «publicadas», «cerradas», «adjudicadas». */
const PASADO = "publicad[ao]s?|publicaron|cerrad[ao]s|cerraron|adjudicad[ao]s|adjudicaron";
const CUANDO = `(?:que )?(?:se )?(${PASADO}|nuev[ao]s|salidas)`;
const DICHO = `(?:que )?(?:se )?(cierr[ae]n?|${PASADO}|nuev[ao]s|salidas)`;
const VERBO = `(?:${DICHO} )?`;
const fechaDe = (verbo: string): Fecha =>
  verbo.startsWith("adjudic") ? "adjudicacion" : /^ci?err/.test(verbo) ? "cierre" : "publicacion";
/** «Que no», «menos las que», «no quiero ver las». Sin «de», ni detrás de «o» o «al»: «menos de 15 días» es un tope. */
const NEGADO =
  "(?:que )?(?:(no|sin|(?<!(?:o|al|lo) )menos|excepto|salvo|quitando|quita|ni|nada) " +
  "(?:(?:l[ao]s|que|quiero|ver|contar|me|interesan?) )*)?";
/** «El 15 de marzo de 2024»: el año, si se dice. */
const DE_ANIO = "(?: del? ((?:19|20)\\d\\d))?";

/** Lee el primer trozo que case y lo tapa con espacios, salvo que `leer` diga que no era eso (`false`). */
export function tapar(texto: string, patron: string, leer: (...grupos: string[]) => boolean | void): string {
  return texto.replace(new RegExp(`(?<![a-z\\d])(?:${patron})(?![a-z\\d])`), (todo: string, ...grupos: string[]) =>
    leer(...grupos) === false ? todo : " ".repeat(todo.length),
  );
}

/**
 * Las fechas del texto, ya sin tildes ni mayúsculas, y lo que queda de él. `hoy`, en días desde
 * 1970. Los cierres miran adelante, y entre las cerradas, atrás: «en enero» es el último que
 * hubo. Lo publicado y lo adjudicado, siempre atrás.
 */
export function leerFechas(
  texto: string,
  hoy: number,
  plazo: Plazo,
): { resto: string; tramos: Partial<Record<Fecha, Tramo>> } {
  const tramos: Partial<Record<Fecha, Tramo>> = {};
  let resto = texto;
  /** «Que no cierren antes del 20»: lo que se lee es justo lo que no se quiere. */
  let niega = false;
  /** Apunta una fecha, o devuelve `false` si no se puede decir con un solo tramo. */
  const poner = (fecha: Fecha, desde: number | null, hasta: number | null): boolean => {
    let nuevo: Tramo = [desde, hasta];
    // «En 15 días» cuenta desde hoy aunque no se diga.
    const soloHasta = desde == null || (desde === hoy && hasta !== hoy);
    if (niega && soloHasta && hasta != null) nuevo = [hasta + 1, null];
    else if (niega && desde != null && (hasta == null || hasta === hastaHoy(fecha))) nuevo = [null, desde - 1];
    else if (niega) return false;
    // Dicha dos veces, la segunda se queda como texto: pisar la primera sin decirlo sería peor.
    if (tramos[fecha]?.some((dia, i) => dia != null && dia !== nuevo[i])) return false;
    tramos[fecha] = nuevo;
    return true;
  };
  /** Lee todos los trozos que casen: «publicadas en noviembre que cierran en enero». */
  const comer = (patron: string, leer: (...grupos: string[]) => boolean) => {
    for (let previo = ""; previo !== resto;) {
      previo = resto;
      resto = tapar(resto, `${NEGADO}(?:${patron})`, (no, ...grupos) => {
        niega = Boolean(no);
        return leer(...grupos);
      });
    }
  };
  const miraAtras = (fecha: Fecha) => fecha !== "cierre" || plazo === "cerradas";
  /** Entre las abiertas ninguna cierra antes de hoy: no hace falta decir desde cuándo. */
  const desdeEl = (fecha: Fecha, dia: number) => (fecha === "cierre" && plazo === "abiertas" ? null : dia);
  /** Nada se ha publicado ni adjudicado después de hoy: no hace falta decir hasta cuándo. */
  const hastaHoy = (fecha: Fecha) => (fecha === "cierre" ? hoy : null);
  /** La de su verbo; sin él, la de otro que aún no tenga fecha: «adjudicadas a Indra en diciembre». */
  const fechaDicha = (verbo: string | undefined, siNo: Fecha = "cierre"): Fecha => {
    if (verbo) return fechaDe(verbo);
    const sueltos = [...resto.matchAll(new RegExp(`(?<![a-z])(?:${PASADO})(?![a-z])`, "g"))];
    return sueltos.map(([suelto]) => fechaDe(suelto)).find((fecha) => !tramos[fecha]) ?? siNo;
  };

  // Primero lo largo: «en los últimos 7 días» antes que «7 días».
  const [anio, mesActual] = diaDeNumero(hoy).split("-").map(Number);
  const domingo = finDeSemana(hoy);
  const primeroDe = (desplazado: number) => primerDiaDeMes(anio, mesActual - 1 + desplazado);
  comer(`(?:${CUANDO} )?(?:en |de )?(?:los |las )?ultim[oa]s (\\d{1,3}) dias`, (verbo, n) => {
    const fecha = fechaDicha(verbo, "publicacion");
    return poner(fecha, hoy - Number(n), hastaHoy(fecha));
  });
  comer(`${CUANDO} (?:de |desde )?(hoy|ayer|esta semana|este mes|este ano)`, (verbo, cuando) => {
    const desde = {
      hoy,
      ayer: hoy - 1,
      "esta semana": domingo - 6,
      "este mes": primeroDe(0),
      "este ano": primerDiaDeMes(anio),
    }[cuando]!;
    const fecha = fechaDe(verbo);
    return poner(fecha, desde, cuando === "ayer" ? desde : hastaHoy(fecha));
  });
  // El año suelto puede ser de otra cosa («licencias 2026»): vale pegado a su verbo o con «en».
  comer(`(?:${DICHO} (?:en |durante )?|en |durante )(?:el )?(?:ano )?((?:19|20)\\d\\d)`, (verbo, cual) => {
    const fecha = fechaDicha(verbo);
    // «Servicios en 2027», entre las abiertas, es cuándo se prestan.
    if (!verbo && fecha === "cierre" && plazo === "abiertas") return false;
    return poner(fecha, primerDiaDeMes(Number(cual)), primerDiaDeMes(Number(cual) + 1) - 1);
  });
  comer(
    `${VERBO}(?:en |hace |dentro de )?(no (?=mas|menos))?` +
      "(?:(mas de|menos de|al menos|minimo|desde|a partir de) )?" +
      "(?:los )?(?:proximos )?(\\d{1,3}) (dias?|semanas?)( o mas| o menos)?",
    (verbo, no, limite, n, u, o) => {
      const fecha = fechaDicha(verbo);
      const dia = hoy + Number(n) * (u.startsWith("s") ? 7 : 1);
      // Por dónde se corta y si se queda lo de después; un «no» se queda con el otro lado.
      let [corte, despues] = [dia + 1, false];
      if (limite === "mas de") despues = true;
      else if (limite === "menos de") corte = dia;
      else if (limite || o === " o mas") [corte, despues] = [dia, true];
      if (no) despues = !despues;
      if (miraAtras(fecha)) {
        // «En 30 días» de lo que ya cerró son los últimos 30.
        const espejo = 2 * hoy - corte;
        return despues ? poner(fecha, null, espejo) : poner(fecha, espejo + 1, hastaHoy(fecha));
      }
      return despues ? poner(fecha, corte, null) : poner(fecha, desdeEl(fecha, hoy), corte - 1);
    },
  );
  const enEstos = (cuando: string, desde: number, hasta: number) =>
    comer(`${VERBO}${cuando}`, (verbo) => {
      const fecha = fechaDicha(verbo);
      return poner(fecha, desde > hoy || hasta < hoy ? desde : desdeEl(fecha, desde), hasta);
    });
  enEstos("ayer", hoy - 1, hoy - 1);
  enEstos("hoy", hoy, hoy);
  enEstos("manana", hoy + 1, hoy + 1);
  enEstos("(?:en )?esta semana", domingo - 6, domingo);
  enEstos("(?:en )?(?:la )?(?:semana que viene|proxima semana)", domingo + 1, domingo + 7);
  enEstos("(?:en )?este mes", primeroDe(0), primeroDe(1) - 1);
  enEstos("(?:en )?(?:el )?(?:mes que viene|proximo mes)", primeroDe(1), primeroDe(2) - 1);
  enEstos("(?:en )?este ano", primerDiaDeMes(anio), primerDiaDeMes(anio + 1) - 1);
  // «El viernes 15 de enero»: manda la fecha.
  const sobra = new RegExp(`(?<![a-z\\d])${DIA_SEMANA},?(?= \\d{1,2}(?: de)? ${MES}(?![a-z\\d]))`, "g");
  resto = resto.replace(sobra, (todo) => " ".repeat(todo.length));
  /** El de su año, si se dice; si no, el primero desde `primero`. */
  const elDia = (d: string, mes: string, suAnio: string | undefined, primero: number) =>
    diaDelMes(d, mes, suAnio ? primerDiaDeMes(Number(suAnio)) : primero);
  comer(
    `${VERBO}(?:entre el|del) +(\\d{1,2})(?: de ${MES}${DE_ANIO})? (?:y el|al) +(\\d{1,2})(?: de)? ${MES}${DE_ANIO}`,
    (verbo, a, mesDeA, anioDeA, b, mesDeB, anioDeB) => {
      const fecha = fechaDicha(verbo);
      const hasta = elDia(b, mesDeB, anioDeB, miraAtras(fecha) ? hoy - 364 : hoy);
      // «Del 28 de diciembre al 8 de enero»: el anterior a ese, aunque ya haya pasado.
      return poner(fecha, elDia(a, mesDeA || mesDeB, anioDeA, hasta - 364), hasta);
    },
  );
  comer(`${VERBO}(?:entre el|del) ${DIA_SEMANA} (?:y el|al) ${DIA_SEMANA}`, (verbo, a, b) => {
    const fecha = fechaDicha(verbo);
    const desde = diaDeLaSemana(a, miraAtras(fecha) ? hoy - 6 : hoy);
    return poner(fecha, desde, diaDeLaSemana(b, desde));
  });
  /** La fecha de «desde el 3 de enero», que es también la de «hasta el 9». */
  let conDesde: Fecha | undefined;
  /** «Antes del 20 de enero», «desde el lunes». `margen`: «antes del» día de hoy ya no queda nada en plazo. */
  const conDia = (patron: string, leer: (fecha: Fecha, dia: number, desde: number | null) => boolean, margen = 0) => {
    const busca = (verbo: string | undefined) => {
      const fecha = verbo || !conDesde ? fechaDicha(verbo) : conDesde;
      const desde = tramos[fecha]?.[0] ?? null;
      const atras = miraAtras(fecha);
      // «Desde el lunes hasta el viernes»: el viernes de detrás de ese lunes.
      const primero = (atras ? (desde ?? hoy) : Math.max(hoy, desde ?? hoy)) + margen;
      // Lo que ya pasó, lo hizo el último de ese nombre: se busca desde un año o una semana antes.
      return { fecha, desde, primero, ultimo: atras && primero >= hoy };
    };
    comer(`${VERBO}${patron} +(\\d{1,2})(?: de)? ${MES}${DE_ANIO}`, (verbo, d, nombre, cual) => {
      const { fecha, desde, primero, ultimo } = busca(verbo);
      return leer(fecha, elDia(d, nombre, cual, ultimo ? primero - 364 : primero), desde);
    });
    comer(`${VERBO}${patron}( proximo| este)? ${DIA_SEMANA}( que viene)?`, (verbo, cual, nombre, queViene) => {
      const { fecha, desde, primero, ultimo } = busca(verbo);
      const delQueViene = cual === " proximo" || queViene;
      const aPartir = delQueViene ? Math.max(primero, hoy + 1) : ultimo ? primero - 6 : primero;
      return leer(fecha, diaDeLaSemana(nombre, aPartir), desde);
    });
  };
  conDia("(?:desde el|a partir del|despues del)", (fecha, dia) => {
    conDesde = fecha;
    return poner(fecha, dia, null);
  });
  conDia("antes del", (fecha, dia, desde) => poner(fecha, desde, dia - 1), 1);
  conDia("(?:hasta el|como tarde el)", (fecha, dia, desde) => poner(fecha, desde, dia));
  conDia("(?:el|este)", (fecha, dia) => poner(fecha, dia, dia));
  comer(`${VERBO}en ${MES}${DE_ANIO}`, (verbo, nombre, cual) => {
    const fecha = fechaDicha(verbo);
    const m = numeroMes(nombre);
    const suAnio = miraAtras(fecha) ? anio - Number(m >= mesActual) : anio + Number(m < mesActual - 1);
    const enAnio = cual ? Number(cual) : suAnio;
    return poner(fecha, primerDiaDeMes(enAnio, m), primerDiaDeMes(enAnio, m + 1) - 1);
  });
  return { resto, tramos };
}
