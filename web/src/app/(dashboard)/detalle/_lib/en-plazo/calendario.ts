/** Los días que se nombran al escribir: «el 15 de enero», «el viernes». Van en días desde 1970. Funciones puras. */
import { diaDeNumero } from "./filtros";

const MESES = "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre";
/** Patrones para una expresión regular, sobre texto ya sin tildes ni mayúsculas. */
export const MES = `(${MESES}|ene|feb|mar|abr|may|jun|jul|ago|sep|oct|nov|dic)`;
const DIAS_SEMANA = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"];
export const DIA_SEMANA = `(${DIAS_SEMANA.join("|")})`;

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
