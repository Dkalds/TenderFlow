/** Las fechas de una frase: «que cierren antes del 20 de enero», «adjudicadas en 2025». Funciones puras, sin React. */
import type { Plazo } from "@/lib/plazo-licitaciones";
import { DIA_SEMANA, diaDeLaSemana, diaDelMes, finDeSemana, MES, numeroMes, primerDiaDeMes } from "./calendario";
import { diaDeNumero, type Tramo } from "./filtros";

type Fecha = "publicacion" | "cierre" | "adjudicacion";

/** De qué fecha se habla cuando la frase lo dice: «publicadas», «cerradas», «adjudicadas». */
const PASADO = "publicad[ao]s?|publicaron|cerrad[ao]s|cerraron|adjudicad[ao]s|adjudicaron";
const DICHO = `(?:que )?(?:se )?(cierr[ae]n?|${PASADO}|nuev[ao]s|salidas)`;
const VERBO = `(?:${DICHO} )?`;
const fechaDe = (verbo: string): Fecha =>
  verbo.startsWith("adjudic") ? "adjudicacion" : /^ci?err/.test(verbo) ? "cierre" : "publicacion";
/** «Menos las», pero no «o menos» ni «al menos», que ponen un tope. */
const MENOS = String.raw`(?<!(?:^|\s)(?:o|al|lo)\s+)menos`;
const NO = `sin|${MENOS}|excepto|exceptuando|salvo|fuera|quita(?:r|ndo)?|exclu(?:ye|yendo|ir)|tampoco|ni|no|nada`;
/** Lo que cabe entre el «no» y lo que niega: «no quiero ver nada de», «que no hayan sido». «Menos de 15 días» es un tope. */
const ENTRE_MEDIAS =
  "de(?! \\d)|en|del|al?|l[ao]s?|el|una?s?|unos|con|por|para|ni|tampoco|nada|que|se|me|tambien|quiero|busco|ver|contar|interesan?|" +
  "inclu(?:ir|y[ae][ns]?)|sean?|son|est[ae]n?|han?|hayan?|sido|fue|fueron|licitacion(?:es)?|concursos?|contratos?";
/** Lo que niega a lo que lleve detrás. */
export const NO_A = `(?<![a-z])(?:${NO}) +(?:(?:${ENTRE_MEDIAS}) +)*`;
/** A un nombre también lo niega «que no hayan sido publicadas por». */
export const NIEGA = new RegExp(`(?<![a-z])(?:${NO}) +(?:(?:${ENTRE_MEDIAS}|publicad[ao]s?|publicaron) +)*$`);
/** Lo mismo delante de una fecha o una cifra. */
export const NEGADO = `(?:que )?(?:(${NO}) (?:(?:${ENTRE_MEDIAS}) +)*)?`;
/** Un «no» que no niega nada de lo leído. «Menos de 3» es un tope, y «nada más que», «solo». */
export const NO_SUELTO = new RegExp(
  `(?<![a-z])(?:${NO})(?![a-z])(?! (?:(?:(?:mas|menos) )?de \\d|mas que |mas $))`,
  "g",
);
/** «…adjudicadas a» alguien, detrás del verbo. */
const A_ALGUIEN = /^\s+(?:solo\s+)?al?\s/;
/** Un verbo que lleva su propia fecha detrás no se la da a otra: «SAP en 2027 publicadas en diciembre». */
const SU_FECHA = new RegExp(
  `^ (?:(?:en|el|del|hace|entre|desde|hasta|antes|de|los) )*(?:\\d|hoy|ayer|est[ea] |ultim|${MES}|${DIA_SEMANA})`,
);
/** «El 15 de marzo de 2024»: el año, si se dice. */
const DE_ANIO = "(?: del? ((?:19|20)\\d\\d))?";

/** En mayúsculas ya no casa nada: del «no entre el 3 y el 9 de enero» no se puede leer «el 9 de enero». */
const apartar = (trozo: string, no = "") =>
  // El de «no adjudicadas ayer» se queda: niega también que tengan ganadora.
  (/adjudic/.test(trozo) ? trozo : trozo.replace(no, " ".repeat(no.length))).toUpperCase();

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
): {
  resto: string;
  tramos: Partial<Record<Fecha, Tramo>>;
  /** Si la palabra que hay ahí lleva su fecha detrás: «menos las cerradas este año». */
  conFecha: (donde: number) => boolean;
} {
  const tramos: Partial<Record<Fecha, Tramo>> = {};
  let resto = texto;
  /** Del trozo que se lee: dónde está, y si se niega. «Que no cierren antes del 20» pide justo las demás. */
  let [aqui, niega] = [0, false];
  /** «Cerradas» ya cerraron, se mire el plazo que se mire. */
  let yaFue = false;
  /** «Menos las adjudicadas a Indra este año»: ni «no a Indra» ni «no este año». */
  let imposible = false;
  /** Dónde acaba cada una de las leídas, de qué es y si era de las que ya cerraron. */
  const leidas: { fin: number; fecha: Fecha; cerro: boolean }[] = [];
  let ultima: Fecha = "cierre";
  const miraAtras = (fecha: Fecha) => fecha !== "cierre" || plazo === "cerradas" || yaFue;
  /** Entre las abiertas ninguna cierra antes de hoy: no hace falta decir desde cuándo. */
  const desdeEl = (fecha: Fecha, dia: number) => (plazo === "abiertas" && !miraAtras(fecha) ? null : dia);
  /** Nada se ha publicado ni adjudicado después de hoy: no hace falta decir hasta cuándo. */
  const hastaHoy = (fecha: Fecha) => (fecha === "cierre" ? hoy : null);

  /** Acota una fecha, o devuelve `false` si con lo que ya se ha dicho no cabe en un solo tramo. */
  const poner = (fecha: Fecha, desde: number | null, hasta: number | null): boolean => {
    let nuevo: Tramo = [desde, hasta];
    if (niega) {
      // «En 15 días» cuenta desde hoy aunque no se diga, y lo que ya pasó, hasta hoy.
      const soloHasta = desde == null || (desde === hoy && hasta !== hoy);
      const soloDesde = hasta == null || (hasta >= hoy && miraAtras(fecha));
      if (soloHasta && hasta != null) nuevo = [hasta + 1, null];
      // Entre todas, «menos las cerradas este año» deja también las que aún no han cerrado: son dos tramos.
      else if (soloDesde && desde != null && !(yaFue && plazo === "todas")) nuevo = [null, desde - 1];
      else return false;
    } else if (yaFue && plazo === "todas") {
      // «Abiertas y cerradas este mes»: las abiertas cierran después. Con «en 2025» serían dos tramos.
      if (hasta != null && hasta < hoy) return false;
      nuevo = [desde, null];
    }
    const [antes, tope] = tramos[fecha] ?? [null, null];
    const primero = Math.max(antes ?? -Infinity, nuevo[0] ?? -Infinity);
    const ultimo = Math.min(tope ?? Infinity, nuevo[1] ?? Infinity);
    if (imposible || primero > ultimo) return false;
    ultima = fecha;
    tramos[fecha] = [Number.isFinite(primero) ? primero : null, Number.isFinite(ultimo) ? ultimo : null];
    return true;
  };
  /** Lee todos los trozos que casen: «publicadas en noviembre que cierran en enero». */
  const comer = (patron: string, leer: (...grupos: string[]) => boolean) => {
    const trozo = new RegExp(`(?<![a-z\\d])${NEGADO}(?:${patron})(?![a-z\\d])`, "g");
    for (let visto = trozo.exec(resto); visto; visto = trozo.exec(resto)) {
      const [todo, no, ...grupos] = visto;
      const fin = visto.index + todo.length;
      [aqui, niega, yaFue, imposible] = [visto.index, Boolean(no), false, false];
      // «Menos las adjudicadas este año a Indra»: el «menos» es de las dos cosas a la vez.
      const deAlguien = niega && /adjudic/.test(todo) && A_ALGUIEN.test(resto.slice(fin));
      if (!deAlguien && leer(...grupos)) {
        leidas.push({ fin, fecha: ultima, cerro: yaFue });
        resto = resto.slice(0, aqui) + " ".repeat(todo.length) + resto.slice(fin);
      } else resto = resto.slice(0, aqui) + apartar(todo, no) + resto.slice(fin);
    }
  };
  /** Los verbos sin fecha: dónde están y si se niegan. Uno negado no la da, salvo que diga a quién no. */
  const sueltos = () =>
    [...resto.matchAll(new RegExp(`(?<![a-z])(?:${PASADO})(?![a-z])`, "g"))].flatMap(({ 0: verbo, index }) => {
      const detras = resto.slice(index + verbo.length);
      const negado = NIEGA.test(resto.slice(0, index));
      const sobra = negado && !(verbo.startsWith("adjudic") && A_ALGUIEN.test(detras));
      const ocupado = tramos[fechaDe(verbo)] || (index > aqui && SU_FECHA.test(detras));
      return ocupado || sobra ? [] : [{ verbo, index, negado }];
    });
  /** «Publicadas desde el lunes, plazo hasta el 20»: el plazo es el cierre. */
  const esPlazo = () => /(?:plazo|abiertas) $/.test(resto.slice(0, aqui));
  /** La de su verbo; sin él, la del que lleve delante o, si no, detrás: «adjudicadas a Indra en diciembre». */
  const fechaDicha = (verbo: string | undefined, siNo: Fecha = "cierre"): Fecha => {
    if (!verbo && siNo === "cierre" && esPlazo()) return siNo;
    const libres = verbo ? [] : sueltos();
    const suelto = libres.filter(({ index }) => index < aqui).at(-1) ?? libres[0];
    const suyo = verbo ?? suelto?.verbo;
    // Mirando las abiertas, «menos las cerradas este año» no pide las que cerraron antes.
    imposible = suelto?.negado || (niega && plazo === "abiertas" && /^cerrad/.test(suyo ?? ""));
    yaFue = suyo?.startsWith("cerr") ?? false;
    return suyo ? fechaDe(suyo) : siNo;
  };
  /** La fecha de «desde el 3 de enero», que es también la de «hasta el 9» y la de «antes del 9». */
  let enlazada: { fecha: Fecha; cerro: boolean } | undefined;
  const fechaDelLimite = (verbo: string | undefined, esTope: boolean, siNo?: Fecha): Fecha => {
    if (verbo || esPlazo()) return fechaDicha(verbo);
    // «Publicadas este año hasta el 30 de junio»: sigue hablando de lo mismo.
    const deAntes = esTope && leidas.find(({ fin }) => fin <= aqui && !resto.slice(fin, aqui).trim());
    const misma = deAntes || enlazada;
    if (!misma) return fechaDicha(verbo, siNo);
    yaFue = misma.cerro;
    return misma.fecha;
  };

  // Primero lo largo: «en los últimos 7 días» antes que «7 días».
  const [anio, mesActual] = diaDeNumero(hoy).split("-").map(Number);
  const domingo = finDeSemana(hoy);
  const primeroDe = (desplazado: number) => primerDiaDeMes(anio, mesActual - 1 + desplazado);
  comer(`${VERBO}(?:en |de )?(?:los |las )?ultim[oa]s (\\d{1,3}) dias`, (verbo, n) => {
    const fecha = fechaDicha(verbo, "publicacion");
    return poner(fecha, hoy - Number(n), hastaHoy(fecha));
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
  // «El viernes 15 de enero»: manda la fecha.
  const sobra = new RegExp(`(?<![a-z\\d])${DIA_SEMANA},?(?= \\d{1,2}(?: de)? ${MES}(?![a-z\\d]))`, "g");
  resto = resto.replace(sobra, (todo) => " ".repeat(todo.length));
  /** El de su año, si se dice; si no, el primero desde `primero`. */
  const elDia = (d: string, mes: string, suAnio: string | undefined, primero: number) =>
    diaDelMes(d, mes, suAnio ? primerDiaDeMes(Number(suAnio)) : primero);
  /** «Antes del 20 de enero», «desde el lunes». `margen`: «antes del» día de hoy ya no queda nada en plazo. */
  const conDia = (patron: string, leer: (fecha: Fecha, dia: number) => boolean, margen = 0) => {
    const busca = (verbo: string | undefined) => {
      const fecha = fechaDelLimite(verbo, patron.includes("hasta"));
      const desde = tramos[fecha]?.[0] ?? hoy;
      const atras = miraAtras(fecha);
      // «Desde el lunes hasta el viernes»: el viernes de detrás de ese lunes.
      const primero = (atras ? desde : Math.max(hoy, desde)) + margen;
      // Lo que ya pasó, lo hizo el último de ese nombre: se busca desde un año o una semana antes.
      return { fecha, primero, ultimo: atras && primero >= hoy };
    };
    comer(`${VERBO}${patron} +(\\d{1,2})(?: de)? ${MES}${DE_ANIO}`, (verbo, d, nombre, cual) => {
      const { fecha, primero, ultimo } = busca(verbo);
      return leer(fecha, elDia(d, nombre, cual, ultimo ? primero - 364 : primero));
    });
    comer(`${VERBO}${patron}( proximo| este)? ${DIA_SEMANA}( que viene)?`, (verbo, cual, nombre, queViene) => {
      const { fecha, primero, ultimo } = busca(verbo);
      const delQueViene = cual === " proximo" || queViene;
      const aPartir = delQueViene ? Math.max(primero, hoy + 1) : ultimo ? primero - 6 : primero;
      return leer(fecha, diaDeLaSemana(nombre, aPartir));
    });
  };
  // Lo que se niega «desde» un día «hasta» otro son dos tramos: entero, como texto.
  const FIN = `(?:el |la )?(?:\\d{1,2}(?: de)? ${MES}${DE_ANIO}|[a-z]+(?: que viene)?)`;
  const deHasta = `(?<![a-z\\d])${NEGADO}${VERBO}(?:desde|a partir|est[ea]) (?:[a-z\\d]+ ){1,6}?hasta ${FIN}(?![a-z\\d])`;
  resto = resto.replace(new RegExp(deHasta, "g"), (todo, no) => (no ? apartar(todo, no) : todo));
  const entreDias = (de: string, al: string) =>
    comer(
      `${VERBO}${de} +(\\d{1,2})(?: de ${MES}${DE_ANIO})? ${al} +(\\d{1,2})(?: de)? ${MES}${DE_ANIO}`,
      (verbo, a, mesDeA, anioDeA, b, mesDeB, anioDeB) => {
        const fecha = fechaDicha(verbo);
        // «Desde el 1 de enero de 2025 hasta el 30 de junio»: el primero que venga después.
        const desdeA = anioDeA && !anioDeB ? elDia(a, mesDeA, anioDeA, 0) : undefined;
        const hasta = elDia(b, mesDeB, anioDeB, desdeA ?? (miraAtras(fecha) ? hoy - 364 : hoy));
        // «Del 28 de diciembre al 8 de enero»: el anterior a ese, aunque ya haya pasado.
        return poner(fecha, elDia(a, mesDeA || mesDeB, anioDeA, hasta - 364), hasta);
      },
    );
  entreDias("desde el", "(?:hasta el|al)");
  conDia("(?:desde el|a partir del|despues del)", (fecha, dia) => {
    enlazada = { fecha, cerro: yaFue };
    return poner(fecha, dia, null);
  });
  const LIMITE = "(?:(desde|a partir del?|despues del?|hasta|como tarde|antes del?) |en |del? )?(?:el |la )?";
  const enEstos = (cuando: string, desde: number, hasta: number) =>
    comer(`${VERBO}${LIMITE}${cuando}`, (verbo, limite) => {
      // «SAP de ayer», sin más, es lo que salió ayer.
      const siNo = hasta < hoy && plazo !== "cerradas" ? "publicacion" : "cierre";
      const esTope = /^(hasta|como)/.test(limite);
      const fecha = limite ? fechaDelLimite(verbo, esTope, siNo) : fechaDicha(verbo, siNo);
      if (esTope) return poner(fecha, null, hasta);
      if (limite?.startsWith("antes")) return poner(fecha, null, desde - 1);
      if (limite) {
        enlazada = { fecha, cerro: yaFue };
        return poner(fecha, limite.startsWith("despues") ? hasta + 1 : desde, null);
      }
      const esAhora = desde <= hoy && hasta >= hoy;
      if (esAhora && verbo && miraAtras(fecha)) return poner(fecha, desde, hastaHoy(fecha));
      return poner(fecha, esAhora ? desdeEl(fecha, desde) : desde, hasta);
    });
  enEstos("ayer (?:y|u|a) hoy", hoy - 1, hoy);
  enEstos("hoy (?:y|o|a) manana", hoy, hoy + 1);
  enEstos("ayer", hoy - 1, hoy - 1);
  enEstos("hoy", hoy, hoy);
  enEstos("pasado manana", hoy + 2, hoy + 2);
  enEstos("manana", hoy + 1, hoy + 1);
  enEstos("esta semana", domingo - 6, domingo);
  enEstos("(?:semana que viene|proxima semana)", domingo + 1, domingo + 7);
  enEstos("este mes", primeroDe(0), primeroDe(1) - 1);
  enEstos("(?:mes que viene|proximo mes)", primeroDe(1), primeroDe(2) - 1);
  enEstos("este ano", primerDiaDeMes(anio), primerDiaDeMes(anio + 1) - 1);
  entreDias("(?:entre el|del)", "(?:y el|al|hasta el)");
  comer(`${VERBO}(?:entre el|del) ${DIA_SEMANA} (?:y el|al) ${DIA_SEMANA}`, (verbo, a, b) => {
    const fecha = fechaDicha(verbo);
    const desde = diaDeLaSemana(a, miraAtras(fecha) ? hoy - 6 : hoy);
    return poner(fecha, desde, diaDeLaSemana(b, desde));
  });
  conDia("antes del", (fecha, dia) => poner(fecha, null, dia - 1), 1);
  conDia("(?:hasta el|como tarde el)", (fecha, dia) => poner(fecha, null, dia));
  conDia("(?:el|este)", (fecha, dia) => poner(fecha, dia, dia));
  comer(`${VERBO}en ${MES}${DE_ANIO}`, (verbo, nombre, cual) => {
    const fecha = fechaDicha(verbo);
    const m = numeroMes(nombre);
    const suAnio = miraAtras(fecha) ? anio - Number(m >= mesActual) : anio + Number(m < mesActual - 1);
    const enAnio = cual ? Number(cual) : suAnio;
    return poner(fecha, primerDiaDeMes(enAnio, m), primerDiaDeMes(enAnio, m + 1) - 1);
  });
  return { resto: resto.toLowerCase(), tramos, conFecha: (donde) => resto[donde] !== texto[donde] };
}
