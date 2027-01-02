/**
 * Los días que quedan para presentar, con cada documento en el suyo.
 *
 * Son días del calendario del órgano. De los de trabajo solo se descuentan
 * sábados y domingos: los festivos cambian con el municipio y no los tenemos.
 */
import { diaYMes } from "@/components/pursuits/pursuit-piezas";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { faltaPresentar, type Pursuit } from "@/hooks/use-pursuits";
import { daysLeft, diaISOEnDias, formatPartesDia } from "@/lib/utils";
import { suave } from "../../_lib/rio";
import { diaCorto } from "./fases-ficha";
import { cuantos, type Frase } from "./frase-fase";
import { HILO, LIENZO, perfilDe, type Perfil } from "./rio-ficha";

/** Más columnas no caben con su fecha escrita. */
const COLUMNAS = 9;

export interface DocumentoOferta {
  clave: string;
  nombre: string;
  listo: boolean;
  /** `AAAA-MM-DD`, o `null` si nadie le ha puesto fecha. */
  vence: string | null;
}

/** Un día o, si no caben de uno en uno, varios seguidos. */
export interface Columna {
  desde: string;
  hasta: string;
  dias: number;
  /** De lunes a viernes. */
  laborables: number;
  documentos: DocumentoOferta[];
}

function esLaborable(dia: string): boolean {
  const semana = new Date(`${dia}T00:00:00Z`).getUTCDay();
  return semana !== 0 && semana !== 6;
}

/**
 * De hoy al cierre, los dos incluidos y siempre en columna propia. Vacío si el
 * plazo pasó o no se ha publicado: no hay días que repartir.
 *
 * Lo pendiente que venció cae en hoy, que es cuando se puede hacer; lo que tenga
 * fecha posterior al cierre, en el cierre. Lo que no la tiene no está en ninguna.
 */
export function columnasDe({
  cierre,
  documentos,
  ahora = Date.now(),
}: {
  cierre: string | null | undefined;
  documentos: readonly DocumentoOferta[];
  ahora?: number;
}): Columna[] {
  const plazo = plazoVisual(cierre, ahora);
  if (!plazo || plazo.banda === "pasado") return [];
  const quedan = plazo.dias;
  const paso = Math.max(1, Math.ceil((quedan - 1) / (COLUMNAS - 2)));
  const inicios = [0];
  for (let dia = 1; dia < quedan; dia += paso) inicios.push(dia);
  if (quedan > 0) inicios.push(quedan);

  const conDia = documentos.flatMap((documento) => {
    const dias = daysLeft(documento.vence, ahora);
    if (dias == null || (documento.listo && dias < 0)) return [];
    return [{ documento, dia: Math.min(quedan, Math.max(0, dias)) }];
  });
  return inicios.map((primero, i) => {
    const siguiente = inicios[i + 1] ?? primero + 1;
    const dias = Array.from({ length: siguiente - primero }, (_, d) => diaISOEnDias(primero + d, ahora));
    return {
      desde: dias[0],
      hasta: dias[dias.length - 1],
      dias: dias.length,
      laborables: dias.filter(esLaborable).length,
      documentos: conDia.filter(({ dia }) => dia >= primero && dia < siguiente).map(({ documento }) => documento),
    };
  });
}

/** Cómo se llama una columna: su día y, debajo, el de la semana o cuántos son de trabajo. */
export function rotuloDe(columna: Columna, esHoy: boolean): { titulo: string; detalle: string } {
  const { desde, hasta, dias, laborables } = columna;
  if (dias === 1) {
    const semana = formatPartesDia(new Date(`${desde}T00:00:00Z`), { weekday: "long", timeZone: "UTC" });
    return { titulo: esHoy ? "Hoy" : diaCorto(desde), detalle: semana };
  }
  const uno = diaYMes(desde);
  const otro = diaYMes(hasta);
  return {
    titulo: `${uno.mes === otro.mes ? uno.dia : diaCorto(desde)} a ${diaCorto(hasta)}`,
    detalle: `${laborables} de trabajo`,
  };
}

/** El borde del lienzo que queda a cada lado de las columnas. */
export const MARGEN_DIAS = 24;
/** Lo que tarda el agua en abrirse entre un día y el siguiente. */
const ORILLA = 16;

/** El centro de la columna `i` de `total`. */
export function centroDe(i: number, total: number): number {
  return MARGEN_DIAS + ((i + 0.5) * (LIENZO.ancho - 2 * MARGEN_DIAS)) / total;
}

/** El río se abre en los días de trabajo y se queda en un hilo el fin de semana. */
export function perfilDeDias(columnas: readonly Columna[]): Perfil {
  const ancho = (LIENZO.ancho - 2 * MARGEN_DIAS) / columnas.length;
  return perfilDe((x) =>
    columnas.reduce((medio, { laborables, dias }, i) => {
      const desde = MARGEN_DIAS + i * ancho;
      const entra = i === 0 ? 1 : suave(desde - ORILLA, desde + ORILLA, x);
      const sale = i === columnas.length - 1 ? 1 : 1 - suave(desde + ancho - ORILLA, desde + ancho + ORILLA, x);
      return Math.max(medio, HILO + 29 * (laborables / dias) * entra * sale);
    }, HILO),
  );
}

/** Qué queda de plazo, contado en días de trabajo. */
function loQueQueda(cierre: string | null | undefined, columnas: readonly Columna[], ahora: number): string {
  const plazo = plazoVisual(cierre, ahora);
  if (!plazo) return "El anuncio no trae plazo.";
  if (plazo.banda === "pasado") return "El plazo ya pasó.";
  if (plazo.dias === 0) return plazo.hora ? `Cierra hoy, a las ${plazo.hora}.` : "Cierra hoy.";
  const laborables = columnas.reduce((suma, columna) => suma + columna.laborables, 0);
  if (laborables === 0) return "Solo queda el fin de semana.";
  return `${laborables === 1 ? "Queda" : "Quedan"} ${cuantos(laborables, "día", "días")} de trabajo.`;
}

export function fraseDeOferta(
  pursuit: Pick<Pursuit, "status" | "submitted_at" | "tender_deadline" | "adjudicacion"> &
    Partial<Pick<Pursuit, "admite_empresas">>,
  kit: { listos: number; total: number; estado_ficha: string } | undefined,
  columnas: readonly Columna[],
  ahora: number = Date.now(),
): Frase {
  const { status } = pursuit;
  if (!faltaPresentar(status)) {
    if (status === "withdrawn" && !pursuit.submitted_at) {
      return { primera: "No se presentó.", segunda: "Se retiró antes.", espera: false };
    }
    const despues = { submitted: "Ahora decide el órgano.", won: "Se ganó.", lost: "Se perdió." }[status as string];
    return {
      primera: "Ya está presentada.",
      segunda:
        pursuit.adjudicacion && status === "submitted" ? "Ya hay adjudicación." : (despues ?? "Se retiró después."),
      espera: false,
    };
  }
  const queda =
    pursuit.admite_empresas && !pursuit.tender_deadline
      ? "Se puede entrar mientras dure el sistema."
      : loQueQueda(pursuit.tender_deadline, columnas, ahora);
  if (!kit) return { primera: "Lo que hay que presentar.", segunda: queda, espera: true };
  if (kit.total === 0) {
    const primera = kit.estado_ficha === "extraida" ? "El pliego no da la lista." : "Falta leer el pliego.";
    return { primera, segunda: queda, espera: true };
  }
  const faltan = kit.total - kit.listos;
  const vencida = plazoVisual(pursuit.tender_deadline, ahora)?.banda === "pasado";
  return faltan === 0
    ? { primera: "Todo listo.", segunda: vencida ? queda : "Falta presentarla.", espera: true }
    : {
        primera: `${faltan === 1 ? "Falta" : "Faltan"} ${cuantos(faltan, "documento", "documentos")}.`,
        segunda: queda,
        espera: true,
      };
}
