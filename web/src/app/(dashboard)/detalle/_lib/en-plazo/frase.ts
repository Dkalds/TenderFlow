/**
 * Leer una frase como filtros: «SAP o Oracle de más de 100 mil, sin Madrid, que
 * cierren antes del 20 de enero». Lo que no se entiende se busca como texto, y se
 * dice cuál es. Funciones puras, sin React ni modelo: responde mientras se escribe.
 */
import { foldText } from "@/lib/utils";
import {
  conCorte,
  diaDeNumero,
  DIMENSIONES,
  esLugar,
  filtrada,
  MAGNITUDES,
  SIN_FILTROS,
  type Dimension,
  type Filtros,
} from "./filtros";
import { finDeSemana } from "./orden";
import { PALABRAS_VACIAS, type Termino } from "./terminos";

export interface Lectura {
  filtros: Filtros;
  /** «Solo Cataluña» sustituye a lo que hubiera; «Cataluña» se suma. */
  solo: boolean;
}

const MESES = "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre";
const MES = `(${MESES}|ene|feb|mar|abr|may|jun|jul|ago|sep|oct|nov|dic)`;
const numeroMes = (mes: string) => MESES.split("|").findIndex((m) => m.startsWith(mes.slice(0, 3)));

const DIAS_SEMANA = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"];
const DIA_SEMANA = `(${DIAS_SEMANA.join("|")})`;

/** «Con un presupuesto» delante de la cifra, que no se busca como texto. */
const DE_IMPORTE = "(?:(?:con |de )?(?:(?:un |el )?(?:presupuesto|importe|valor) ))?";
/** «Licencias 2026 a 2027»: un número suelto que puede ser un año, sin unidad ni moneda, no es un importe. */
const ANIO = String.raw`(?!(?:19|20)\d\d(?!\d|[.,]\d|\s*(?:mil|millon|millones|k|m|€|eur|euros)(?![a-z])))`;
const CIFRA = String.raw`(\d[\d.,]*)\s*(mil(?!l)|k|millones|millon|m)?(?:\s*(€|euros|eur))?(?![a-z\d])`;
const IMPORTE = `${ANIO}${CIFRA}`;
const CIERRAN = "(?:que )?(?:cierran? |cierren? )?";

function importe(cifra: string, unidad: string | undefined): number {
  const n = Number.parseFloat(cifra.replace(/\.(?=\d{3})/g, "").replace(",", "."));
  return n * (!unidad ? 1 : /^(mil|k)$/.test(unidad) ? 1e3 : 1e6);
}

/** Por debajo de mil euros y sin unidad es un número cualquiera: «menos de 3 lotes». */
const esImporte = (v: number, unidad: string | undefined) => Number.isFinite(v) && (!!unidad || v >= 1000);

const primerDiaDeMes = (anio: number, mes: number) => Date.UTC(anio, mes, 1) / 86_400_000;

/** El primer «15 de enero» desde `primero`: los plazos miran adelante, y uno que ya pasó es el del año siguiente. */
function diaDelMes(dia: string, mes: string, primero: number): number {
  const anio = Number(diaDeNumero(primero).slice(0, 4));
  const en = (a: number) => primerDiaDeMes(a, numeroMes(mes)) + Number(dia) - 1;
  return en(anio) < primero ? en(anio + 1) : en(anio);
}

/** El primer «viernes» desde `primero`, él incluido. El día 0 fue jueves. */
const diaDeLaSemana = (nombre: string, primero: number) =>
  primero + ((((DIAS_SEMANA.indexOf(nombre) - 3 - primero) % 7) + 7) % 7);

/** Lo que niega al nombre que lleva detrás, con lo que cabe entre medias: «no quiero ver nada de SAP». */
const NIEGA =
  /(?<![a-z])(sin|menos|excepto|salvo|fuera|quitando|quita|ni|no|nada)\s+(?:(?:de|en|del|la|el|los|las|nada|sean?|esten?|quiero|ver|me|interesan?|incluyan?)\s+)*$/;
/** Lo que puede ir entre dos nombres de una misma lista: «sin SAP, Oracle ni Sage». */
const ENLACE = /^[\s,;]*(?:(?:y|e|o|u|ni|de|del|la|el|los|las|en)[\s,;]+)*$/;

/**
 * Lee la frase. `hoy` en días desde 1970. Cada trozo reconocido se tapa con espacios
 * del mismo largo: así lo que queda se recupera de la frase original, con sus tildes.
 */
export function leerFrase(frase: string, terminos: readonly Termino[], hoy: number): Lectura {
  const original = ` ${frase.normalize("NFC").replace(/\s+/g, " ")} `;
  let resto = foldText(original);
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
  comer("(?:publicadas? |nuevas |salidas )?(?:en |de )?(?:los |las )?ultim[oa]s (\\d{1,3}) dias", (n) => {
    filtros.tramos.publicacion = [hoy - Number(n), null];
  });
  comer("(?:publicadas? |nuevas )(?:de |desde )?(hoy|ayer|esta semana)", (cuando) => {
    filtros.tramos.publicacion = [cuando === "hoy" ? hoy : cuando === "ayer" ? hoy - 1 : finDeSemana(hoy) - 6, null];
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
      if (despues) cierre(corte, null);
      else cierre(null, corte - 1);
    },
  );
  comer("(?:que )?(?:cierran? |cierren? )?hoy", () => cierre(null, hoy));
  comer("(?:que )?(?:cierran? |cierren? )?manana", () => cierre(hoy + 1, hoy + 1));
  comer("(?:que )?(?:cierran? |cierren? )?(?:en )?esta semana", () => cierre(null, finDeSemana(hoy)));
  comer("(?:que )?(?:cierran? |cierren? )?(?:en )?(?:la )?(?:semana que viene|proxima semana)", () =>
    cierre(finDeSemana(hoy) + 1, finDeSemana(hoy) + 7),
  );
  const [anio, mesActual] = diaDeNumero(hoy).split("-").map(Number);
  const mes = (desplazado: number) =>
    cierre(
      desplazado ? primerDiaDeMes(anio, mesActual - 1 + desplazado) : null,
      primerDiaDeMes(anio, mesActual + desplazado) - 1,
    );
  comer("(?:que )?(?:cierran? |cierren? )?(?:en )?este mes", () => mes(0));
  comer("(?:que )?(?:cierran? |cierren? )?(?:en )?(?:el )?(?:mes que viene|proximo mes)", () => mes(1));
  // «El viernes 15 de enero»: manda la fecha.
  const sobra = new RegExp(`(?<![a-z\\d])${DIA_SEMANA},?(?= \\d{1,2}(?: de)? ${MES}(?![a-z\\d]))`, "g");
  resto = resto.replace(sobra, (todo) => " ".repeat(todo.length));
  comer(
    `${CIERRAN}(?:entre el|del) +(\\d{1,2})(?: de ${MES})? (?:y el|al) +(\\d{1,2})(?: de)? ${MES}`,
    (a, mesDeA, b, mesDeB) => {
      const hasta = diaDelMes(b, mesDeB, hoy);
      // «Del 28 de diciembre al 8 de enero»: el anterior a ese, aunque ya haya pasado.
      cierre(diaDelMes(a, mesDeA || mesDeB, hasta - 364), hasta);
    },
  );
  comer(`${CIERRAN}(?:entre el|del) ${DIA_SEMANA} (?:y el|al) ${DIA_SEMANA}`, (a, b) => {
    const desde = diaDeLaSemana(a, hoy);
    cierre(desde, diaDeLaSemana(b, desde));
  });
  /** «Antes del 20 de enero», «desde el lunes»: `primero` es el primer día que puede ser. */
  const conDia = (patron: string, poner: (dia: number) => void, primero = hoy) => {
    comer(`${CIERRAN}${patron} +(\\d{1,2})(?: de)? ${MES}`, (d, nombre) => poner(diaDelMes(d, nombre, primero)));
    comer(`${CIERRAN}${patron}( proximo| este)? ${DIA_SEMANA}( que viene)?`, (cual, nombre, queViene) =>
      poner(diaDeLaSemana(nombre, cual === " proximo" || queViene ? Math.max(primero, hoy + 1) : primero)),
    );
  };
  conDia("(?:desde el|a partir del|despues del)", (dia) => cierre(dia, null));
  // «Desde el lunes hasta el viernes»: el viernes de detrás de ese lunes.
  const [desdeEl] = filtros.tramos.cierre;
  const primero = Math.max(hoy, desdeEl ?? hoy);
  // «Antes del» día de hoy ya no queda nada en plazo.
  conDia("antes del", (dia) => cierre(desdeEl, dia - 1), primero + 1);
  conDia("(?:hasta el|como tarde el)", (dia) => cierre(desdeEl, dia), primero);
  conDia("(?:el|este)", (dia) => cierre(dia, dia));
  comer(`${CIERRAN}en ${MES}`, (nombre) => {
    const m = numeroMes(nombre);
    const enAnio = m < mesActual - 1 ? anio + 1 : anio;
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

  // Los nombres, de más largo a más corto: «Ayuntamiento de Madrid» antes que «Madrid».
  const vistos: (Termino & { inicio: number; fin: number })[] = [];
  for (const termino of [...terminos].sort((a, b) => b.nombre.length - a.nombre.length)) {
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

  const palabras = [...resto.matchAll(/[^\s,;]+/g)].filter(([p]) => !PALABRAS_VACIAS.has(p) && /[a-z\d]/.test(p));
  // Una letra rara puede cambiar de largo al plegarla: entonces no se puede volver a la original.
  const fuente = original.length === resto.length ? original : resto;
  return {
    filtros: { ...leidos, q: palabras.map((m) => fuente.slice(m.index, m.index + m[0].length)).join(" ") },
    solo: /(?<![a-z])(solo|solamente)(?![a-z])/.test(foldText(original)),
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
