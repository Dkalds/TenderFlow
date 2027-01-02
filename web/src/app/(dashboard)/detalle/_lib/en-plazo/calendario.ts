/** Los días que se nombran al escribir: «el 15 de enero», «el viernes». Van en días desde 1970. Funciones puras. */
import { diaDeNumero } from "./filtros";

const MESES = "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre";
/** Patrones para una expresión regular, sobre texto ya sin tildes ni mayúsculas. */
export const MES = `(${MESES}|ene|feb|mar|abr|may|jun|jul|ago|sep|oct|nov|dic)`;
const DIAS_SEMANA = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"];
export const DIA_SEMANA = `(${DIAS_SEMANA.join("|")})`;

const EN_DIAS: readonly (readonly [string, number])[] = [
  ["dia", 1],
  ["semana", 7],
  ["quincena", 15],
  ["mes", 365 / 12],
  ["trimestre", 365 / 4],
  ["semestre", 365 / 2],
  ["ano", 365],
];
/** En lo que se cuenta un plazo. */
export const UNIDAD = "(dias?|semanas?|quincenas?|mes(?:es)?|trimestres?|semestres?|anos?)";
export const diasDe = (n: number, unidad: string) =>
  Math.round(n * EN_DIAS.find(([nombre]) => unidad.startsWith(nombre))![1]);

/** El número de un mes, desde 0. */
export const numeroMes = (mes: string) => MESES.split("|").findIndex((m) => m.startsWith(mes.slice(0, 3)));

/** El primer día de un mes (0, enero); los meses que no caben en el año corren al siguiente. */
export const primerDiaDeMes = (anio: number, mes = 0) => Date.UTC(anio, mes) / 86_400_000;

/** El primer «15 de enero» desde `primero`: los plazos miran adelante, y uno que ya pasó es el del año siguiente. */
export function diaDelMes(dia: string, mes: string, primero: number): number {
  const anio = Number(diaDeNumero(primero).slice(0, 4));
  const en = (a: number) => primerDiaDeMes(a, numeroMes(mes)) + Number(dia) - 1;
  return en(anio) < primero ? en(anio + 1) : en(anio);
}

/** El primer «viernes» desde `primero`, él incluido. El día 0 fue jueves. */
export const diaDeLaSemana = (nombre: string, primero: number) =>
  primero + ((((DIAS_SEMANA.indexOf(nombre) - 3 - primero) % 7) + 7) % 7);

/** Domingo de la semana de un día: la semana empieza en lunes. */
export const finDeSemana = (dia: number) => dia + (6 - ((((dia + 3) % 7) + 7) % 7));

/** Lo que se nombra sin cifras, «hoy», «esta semana», «el trimestre que viene», y de qué día a qué día va. */
export function periodos(hoy: number): (readonly [cuando: string, desde: number, hasta: number])[] {
  const [anio, mes] = diaDeNumero(hoy).split("-").map(Number);
  const domingo = finDeSemana(hoy);
  const MESES_QUE_DURA = { mes: 1, trimestre: 3, semestre: 6, ano: 12 };
  return [
    // Primero lo largo: «pasado mañana» antes que «mañana».
    ["ayer (?:y|u|a) hoy", hoy - 1, hoy],
    ["hoy (?:y|o|a) manana", hoy, hoy + 1],
    ["ayer", hoy - 1, hoy - 1],
    ["hoy", hoy, hoy],
    ["pasado manana", hoy + 2, hoy + 2],
    ["manana", hoy + 1, hoy + 1],
    ["(?:fin de semana que viene|proximo fin de semana)", domingo + 6, domingo + 7],
    ["(?:(?:este|el) |(?<=del ))fin de semana", domingo - 1, domingo],
    ["esta semana", domingo - 6, domingo],
    ["(?:semana que viene|proxima semana)", domingo + 1, domingo + 7],
    ["(?:semana pasada|pasada semana)", domingo - 13, domingo - 7],
    ...Object.entries(MESES_QUE_DURA).flatMap(([nombre, n]) => {
      const primero = mes - 1 - ((mes - 1) % n);
      const entero = (cuando: string, cual: number) =>
        [cuando, primerDiaDeMes(anio, primero + cual * n), primerDiaDeMes(anio, primero + (cual + 1) * n) - 1] as const;
      return [
        entero(`este ${nombre}`, 0),
        entero(`(?:${nombre} que viene|proximo ${nombre})`, 1),
        entero(`(?:${nombre} pasado|pasado ${nombre})`, -1),
      ];
    }),
  ];
}
