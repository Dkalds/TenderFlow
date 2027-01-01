/**
 * Leer una frase como filtros: «SAP o Oracle de más de 100 mil, sin Madrid, que
 * cierren antes del 20 de enero». Lo que no se entiende se busca como texto, y se
 * dice cuál es. Funciones puras, sin React ni modelo: responde mientras se escribe.
 */
import type { Plazo } from "@/lib/plazo-licitaciones";
import { foldText } from "@/lib/utils";
import { DIA_SEMANA, diaDeLaSemana, diaDelMes, finDeSemana, MES, numeroMes, primerDiaDeMes } from "./calendario";
import {
  conCorte,
  diaDeNumero,
  DIMENSIONES,
  esLugar,
  filtrada,
  MAGNITUDES,
  SIN_DATO,
  SIN_FILTROS,
  type Dimension,
  type Filtros,
} from "./filtros";
import { PALABRAS_VACIAS, type Termino } from "./terminos";

export interface Lectura {
  filtros: Filtros;
  /** «Solo Cataluña» sustituye a lo que hubiera; «Cataluña» se suma. */
  solo: boolean;
  /** Las que pide: «SAP cerradas», «adjudicadas en 2025». Si no lo dice, `null`. */
  plazo: Plazo | null;
}

/** «Con un presupuesto» delante de la cifra, que no se busca como texto. */
const DE_IMPORTE = "(?:(?:con |de )?(?:(?:un |el )?(?:presupuesto|importe|valor) ))?";
/** «Licencias 2026 a 2027»: un número suelto que puede ser un año, sin unidad ni moneda, no es un importe. */
const ANIO = String.raw`(?!(?:19|20)\d\d(?!\d|[.,]\d|\s*(?:mil|millon|millones|k|m|€|eur|euros)(?![a-z])))`;
const CIFRA = String.raw`(\d[\d.,]*)\s*(mil(?!l)|k|millones|millon|m)?(?:\s*(€|euros|eur))?(?![a-z\d])`;
const IMPORTE = `${ANIO}${CIFRA}`;
const CIERRAN = "(?:que )?(?:cierr[ae]n? |cerraron |cerrad[ao]s )?";
/** De qué fecha se habla cuando la frase lo dice: «publicadas», «cerradas», «adjudicadas». */
const CUANDO = "(?:que )?(?:se )?(publicad[ao]s?|nuev[ao]s|salidas|cerrad[ao]s|cerraron|adjudicad[ao]s|adjudicaron)";
const fechaDe = (verbo = "") =>
  verbo.startsWith("adjudic") ? "adjudicacion" : verbo.startsWith("cerr") ? "cierre" : "publicacion";

/** El plazo que se nombra. «Adjudicadas» vale entre todas; «cerradas», no. */
function plazoDicho(texto: string, actual: Plazo): Plazo | null {
  // «Abiertos» no: son los procedimientos.
  const [dicho] = /(?<![a-z])(abiertas|cerrad[ao]s|cerraron|adjudicad[ao]s|adjudicaron)(?![a-z])/.exec(texto) ?? [];
  if (!dicho) return null;
  if (dicho === "abiertas") return dicho;
  return dicho.startsWith("adjudic") && actual === "todas" ? null : "cerradas";
}

function importe(cifra: string, unidad: string | undefined): number {
  const n = Number.parseFloat(cifra.replace(/\.(?=\d{3})/g, "").replace(",", "."));
  return n * (!unidad ? 1 : /^(mil|k)$/.test(unidad) ? 1e3 : 1e6);
}

/** Por debajo de mil euros y sin unidad es un número cualquiera: «menos de 3 lotes». */
const esImporte = (v: number, unidad: string | undefined) => Number.isFinite(v) && (!!unidad || v >= 1000);

/** Lo que niega al nombre que lleva detrás, con lo que cabe entre medias: «no quiero ver nada de SAP». */
const NIEGA =
  /(?<![a-z])(sin|menos|excepto|salvo|fuera|quitando|quita|ni|no|nada)\s+(?:(?:de|en|del|la|el|los|las|nada|sean?|esten?|quiero|ver|me|interesan?|incluyan?)\s+)*$/;
/** Lo que puede ir entre dos nombres de una misma lista: «sin SAP, Oracle ni Sage». */
const ENLACE = /^[\s,;]*(?:(?:y|e|o|u|ni|de|del|la|el|los|las|en)[\s,;]+)*$/;

/** Los nombres, de más largo a más corto: «Ayuntamiento de Madrid» antes que «Madrid». Son miles y se lee a cada tecla. */
const ordenados = new WeakMap<readonly Termino[], readonly Termino[]>();
function deLargoACorto(terminos: readonly Termino[]): readonly Termino[] {
  const ya = ordenados.get(terminos) ?? [...terminos].sort((a, b) => b.nombre.length - a.nombre.length);
  ordenados.set(terminos, ya);
  return ya;
}

/**
 * Lee la frase. `hoy` en días desde 1970. Cada trozo reconocido se tapa con espacios
 * del mismo largo: así lo que queda se recupera de la frase original, con sus tildes.
 * Las fechas miran adelante, y entre las cerradas, atrás: «en enero» es el último que hubo.
 */
export function leerFrase(
  frase: string,
  terminos: readonly Termino[],
  hoy: number,
  actual: Plazo = "abiertas",
): Lectura {
  const original = ` ${frase.normalize("NFC").replace(/\s+/g, " ")} `;
  let resto = foldText(original);
  const pedido = plazoDicho(resto, actual);
  const adjudicadas = /(?<![a-z])adjudicad[ao]s(?![a-z])/.test(resto);
  const plazo = pedido ?? actual;
  const atras = plazo === "cerradas";
  /** Entre las abiertas ninguna cierra antes de hoy: no hace falta decir desde cuándo. */
  const desdeEl = (dia: number) => (plazo === "abiertas" ? null : dia);
  const filtros = { ...SIN_FILTROS, tramos: { ...SIN_FILTROS.tramos } };
  const comer = (patron: string, leer: (...grupos: string[]) => boolean | void) => {
    resto = resto.replace(new RegExp(`(?<![a-z\\d])(?:${patron})(?![a-z\\d])`), (todo: string, ...grupos: string[]) =>
      leer(...grupos) === false ? todo : " ".repeat(todo.length),
    );
  };
  const cierre = (desde: number | null, hasta: number | null) => {
    filtros.tramos.cierre = [desde, hasta];
  };

  // Primero lo largo: «en los últimos 7 días» antes que «7 días», «entre» antes que «más de».
  const [anio, mesActual] = diaDeNumero(hoy).split("-").map(Number);
  comer(`(?:${CUANDO} )?(?:en |de )?(?:los |las )?ultim[oa]s (\\d{1,3}) dias`, (verbo, n) => {
    const fecha = fechaDe(verbo);
    filtros.tramos[fecha] = [hoy - Number(n), fecha === "cierre" ? hoy : null];
  });
  comer(`${CUANDO} (?:de |desde )?(hoy|ayer|esta semana|este mes|este ano)`, (verbo, cuando) => {
    const desde = {
      hoy,
      ayer: hoy - 1,
      "esta semana": finDeSemana(hoy) - 6,
      "este mes": primerDiaDeMes(anio, mesActual - 1),
      "este ano": primerDiaDeMes(anio, 0),
    }[cuando]!;
    const fecha = fechaDe(verbo);
    filtros.tramos[fecha] = [desde, fecha === "cierre" ? hoy : null];
  });
  comer(`${CUANDO} (?:en |durante )?(?:el )?(?:ano )?((?:19|20)\\d\\d)`, (verbo, cual) => {
    filtros.tramos[fechaDe(verbo)] = [primerDiaDeMes(Number(cual), 0), primerDiaDeMes(Number(cual), 12) - 1];
  });
  // Sin el «entre», solo una unidad o una moneda dicen que es dinero: «expediente 1234-5678», «1500 a 3000 usuarios».
  const rango =
    (conEntre: boolean) =>
    (...[a, ua, moneda, b, ub, otra]: string[]) => {
      const pareceAnio = [a, b].some((n) => /^(19|20)\d\d$/.test(n));
      const esDinero = ua || moneda || ub || otra || (conEntre && !pareceAnio);
      const [desde, hasta] = [importe(a, ua || ub), importe(b, ub)];
      if (!esDinero || !esImporte(hasta, ub)) return false;
      filtros.tramos.importe = [Math.min(desde, hasta), Math.max(desde, hasta)];
    };
  comer(`${DE_IMPORTE}(?:de )?entre ${CIFRA} y ${CIFRA}`, rango(true));
  comer("(?:con )?(?:un )?score (?:(?:de|desde|mas|por|encima|minimo|al|que) )*(\\d{1,3})(?: o mas)?", (n) => {
    filtros.tramos.score = [Math.min(100, Number(n)), null];
  });
  comer("(?:las )?calientes?", () => {
    filtros.tramos.score = [75, null];
  });
  comer(
    "(?:que )?(?:(no )?cierr[ae]n? )?(?:en |dentro de )?(no (?=mas|menos))?" +
      "(?:(mas de|menos de|al menos|minimo|desde|a partir de) )?" +
      "(?:los )?(?:proximos )?(\\d{1,3}) (dias?|semanas?)( o mas| o menos)?",
    (noCierran, no, limite, n, u, o) => {
      const dia = hoy + Number(n) * (u.startsWith("s") ? 7 : 1);
      // Por dónde se corta y si se queda lo de después; un «no» se queda con el otro lado.
      let [corte, despues] = [dia + 1, false];
      if (limite === "mas de") despues = true;
      else if (limite === "menos de") corte = dia;
      else if (limite || o === " o mas") [corte, despues] = [dia, true];
      if (noCierran || no) despues = !despues;
      if (atras) {
        // «En 30 días» de lo que ya cerró son los últimos 30.
        const espejo = 2 * hoy - corte;
        return despues ? cierre(null, espejo) : cierre(espejo + 1, hoy);
      }
      if (despues) cierre(corte, null);
      else cierre(desdeEl(hoy), corte - 1);
    },
  );
  comer(`${CIERRAN}hoy`, () => cierre(desdeEl(hoy), hoy));
  comer(`${CIERRAN}manana`, () => cierre(hoy + 1, hoy + 1));
  comer(`${CIERRAN}(?:en )?esta semana`, () => cierre(desdeEl(finDeSemana(hoy) - 6), finDeSemana(hoy)));
  comer(`${CIERRAN}(?:en )?(?:la )?(?:semana que viene|proxima semana)`, () =>
    cierre(finDeSemana(hoy) + 1, finDeSemana(hoy) + 7),
  );
  const mes = (desplazado: number) => {
    const primero = primerDiaDeMes(anio, mesActual - 1 + desplazado);
    cierre(desplazado ? primero : desdeEl(primero), primerDiaDeMes(anio, mesActual + desplazado) - 1);
  };
  comer(`${CIERRAN}(?:en )?este mes`, () => mes(0));
  comer(`${CIERRAN}(?:en )?(?:el )?(?:mes que viene|proximo mes)`, () => mes(1));
  // «El viernes 15 de enero»: manda la fecha.
  const sobra = new RegExp(`(?<![a-z\\d])${DIA_SEMANA},?(?= \\d{1,2}(?: de)? ${MES}(?![a-z\\d]))`, "g");
  resto = resto.replace(sobra, (todo) => " ".repeat(todo.length));
  comer(
    `${CIERRAN}(?:entre el|del) +(\\d{1,2})(?: de ${MES})? (?:y el|al) +(\\d{1,2})(?: de)? ${MES}`,
    (a, mesDeA, b, mesDeB) => {
      const hasta = diaDelMes(b, mesDeB, atras ? hoy - 364 : hoy);
      // «Del 28 de diciembre al 8 de enero»: el anterior a ese, aunque ya haya pasado.
      cierre(diaDelMes(a, mesDeA || mesDeB, hasta - 364), hasta);
    },
  );
  comer(`${CIERRAN}(?:entre el|del) ${DIA_SEMANA} (?:y el|al) ${DIA_SEMANA}`, (a, b) => {
    const desde = diaDeLaSemana(a, atras ? hoy - 6 : hoy);
    cierre(desde, diaDeLaSemana(b, desde));
  });
  /** «Antes del 20 de enero», «desde el lunes»: `primero` es el primer día que puede ser. */
  const conDia = (patron: string, poner: (dia: number) => void, primero = hoy) => {
    // Lo que ya cerró, lo hizo el último de ese nombre: se busca desde un año o una semana antes.
    const pasado = atras && primero >= hoy;
    comer(`${CIERRAN}${patron} +(\\d{1,2})(?: de)? ${MES}`, (d, nombre) =>
      poner(diaDelMes(d, nombre, pasado ? primero - 364 : primero)),
    );
    comer(`${CIERRAN}${patron}( proximo| este)? ${DIA_SEMANA}( que viene)?`, (cual, nombre, queViene) => {
      const delQueViene = cual === " proximo" || queViene;
      poner(diaDeLaSemana(nombre, delQueViene ? Math.max(primero, hoy + 1) : pasado ? primero - 6 : primero));
    });
  };
  conDia("(?:desde el|a partir del|despues del)", (dia) => cierre(dia, null));
  // «Desde el lunes hasta el viernes»: el viernes de detrás de ese lunes.
  const [desde] = filtros.tramos.cierre;
  const primero = atras ? (desde ?? hoy) : Math.max(hoy, desde ?? hoy);
  // «Antes del» día de hoy ya no queda nada en plazo.
  conDia("antes del", (dia) => cierre(desde, dia - 1), primero + 1);
  conDia("(?:hasta el|como tarde el)", (dia) => cierre(desde, dia), primero);
  conDia("(?:el|este)", (dia) => cierre(dia, dia));
  comer(`${CIERRAN}en ${MES}`, (nombre) => {
    const m = numeroMes(nombre);
    const enAnio = atras ? anio - Number(m >= mesActual) : anio + Number(m < mesActual - 1);
    cierre(primerDiaDeMes(enAnio, m), primerDiaDeMes(enAnio, m + 1) - 1);
  });
  // «De 100 a 300 mil euros», sin el «entre».
  comer(`${DE_IMPORTE}(?:de )?${CIFRA}(?: a | ?[-–] ?)${CIFRA}`, rango(false));
  comer(
    `${DE_IMPORTE}(?:de )?(?:mas de|desde|minimo|al menos|a partir de|por encima de|superior a|mayor de|mayor que) ${IMPORTE}`,
    (n, u) => {
      const v = importe(n, u);
      if (!esImporte(v, u)) return false;
      filtros.tramos.importe = [v, filtros.tramos.importe[1]];
    },
  );
  const TOPE = "menos de|hasta|maximo|como mucho|por debajo de|inferior a|menor de|menor que";
  comer(`${DE_IMPORTE}(?:de )?(?:${TOPE}) ${IMPORTE}`, (n, u) => {
    const v = importe(n, u);
    if (!esImporte(v, u)) return false;
    filtros.tramos.importe = [filtros.tramos.importe[0], v];
  });

  const vistos: (Termino & { inicio: number; fin: number })[] = [];
  for (const termino of deLargoACorto(terminos)) {
    let inicio = resto.indexOf(termino.nombre);
    while (termino.nombre && inicio >= 0) {
      const fin = inicio + termino.nombre.length;
      if (/[a-z\d]/.test(resto[inicio - 1] ?? " ") || /[a-z\d]/.test(resto[fin] ?? " ")) {
        inicio = resto.indexOf(termino.nombre, fin);
        continue;
      }
      vistos.push({ ...termino, inicio, fin });
      resto = resto.slice(0, inicio) + " ".repeat(termino.nombre.length) + resto.slice(fin);
      inicio = resto.indexOf(termino.nombre, fin);
    }
  }
  let leidos: Filtros = filtros;
  let previo = null as { d: Dimension; fin: number; fuera: boolean } | null;
  for (const { d, valor, inicio, fin } of vistos.sort((a, b) => a.inicio - b.inicio)) {
    const siguen: boolean = previo?.d === d && previo.fuera && ENLACE.test(resto.slice(previo.fin, inicio));
    const fuera: boolean = siguen || NIEGA.test(resto.slice(previo?.fin ?? 0, inicio));
    const { si, no } = leidos.cortes[d];
    if (!si.includes(valor) && !no.includes(valor)) {
      leidos = conCorte(leidos, d, fuera ? { si, no: [...no, valor] } : { si: [...si, valor], no });
    }
    previo = { d, fin, fuera };
  }
  // «Adjudicadas», sin decir a quién: las que tienen adjudicatario.
  if (adjudicadas && !leidos.cortes.adjudicatario.si.length) {
    leidos = conCorte(leidos, "adjudicatario", { si: [], no: [...leidos.cortes.adjudicatario.no, SIN_DATO] });
  }

  const palabras = [...resto.matchAll(/[^\s,;]+/g)].filter(([p]) => !PALABRAS_VACIAS.has(p) && /[a-z\d]/.test(p));
  // Una letra rara puede cambiar de largo al plegarla: entonces no se puede volver a la original.
  const fuente = original.length === resto.length ? original : resto;
  return {
    filtros: { ...leidos, q: palabras.map((m) => fuente.slice(m.index, m.index + m[0].length)).join(" ") },
    solo: /(?<![a-z])(solo|solamente)(?![a-z])/.test(foldText(original)),
    plazo: pedido,
  };
}

/** Los filtros de antes con lo leído encima. Lo último que se dice manda. */
export function sumarLectura(antes: Filtros, { filtros, solo }: Lectura): Filtros {
  // El texto sustituye al de antes: corregir «salesfroce» no es buscar las dos.
  let juntos: Filtros = { ...antes, q: filtros.q || antes.q };
  const hayLugar = filtros.cortes.ccaa.si.length + filtros.cortes.provincia.si.length > 0;
  for (const d of DIMENSIONES) {
    const { si, no } = filtros.cortes[d];
    const sustituye = solo && (esLugar(d) ? hayLugar : si.length > 0);
    const previos = sustituye ? SIN_FILTROS.cortes[d] : antes.cortes[d];
    juntos = conCorte(juntos, d, {
      si: [...new Set([...previos.si.filter((v) => !no.includes(v)), ...si])],
      no: [...new Set([...previos.no.filter((v) => !si.includes(v)), ...no])],
    });
  }
  const tramos = { ...juntos.tramos };
  for (const m of MAGNITUDES) if (filtrada(filtros, m)) tramos[m] = filtros.tramos[m];
  return { ...juntos, tramos };
}
