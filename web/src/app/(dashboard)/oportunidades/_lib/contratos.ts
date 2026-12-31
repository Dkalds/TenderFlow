/**
 * El eje de tiempo de «Contratos»: qué meses se ven, dónde cae cada contrato y
 * qué dice la cabecera del que acaba antes.
 *
 * La ventana del nuevo concurso (`relicitacion_*`) la estima la API, de 6 a 3
 * meses antes del fin; aquí solo se coloca.
 */
import { fechaCorta } from "@/lib/adjudicacion-prevista";
import type { ContratoCartera } from "@/lib/cartera";
import { formatMonth } from "@/lib/utils";

const MESES_ANTES = 6;
const MESES_EJE = 24;
const GROSOR_MAX = 36;
const GROSOR_MIN = 8;

const instante = (dia: string) => Date.parse(`${dia.slice(0, 10)}T00:00:00Z`);

/** `2027-04-01` → «abr 2027». */
export const mesYAnio = (dia: string) => formatMonth(dia.slice(0, 7), true);

export interface Eje {
  /** Dónde cae un día, en % del carril. Lo que se sale se queda en el borde. */
  x: (dia: string) => number;
  hoy: number;
  /** Los cambios de trimestre, menos el que taparía el rótulo de hoy. */
  marcas: { texto: string; x: number }[];
}

/** De seis meses atrás a año y medio vista, desde el día 1. */
export function ejeDeMeses(hoy: string): Eje {
  const [anio, mes] = hoy.split("-").map(Number);
  const primero = (i: number) => Date.UTC(anio, mes - 1 - MESES_ANTES + i, 1);
  const inicio = primero(0);
  const fin = primero(MESES_EJE);
  const enEje = (ms: number) => Math.min(100, Math.max(0, ((ms - inicio) / (fin - inicio)) * 100));
  const xHoy = enEje(instante(hoy));
  return {
    x: (dia) => enEje(instante(dia)),
    hoy: xHoy,
    marcas: Array.from({ length: MESES_EJE }, (_, i) => primero(i))
      .filter((ms) => new Date(ms).getUTCMonth() % 3 === 0 && Math.abs(enEje(ms) - xHoy) > 7)
      .map((ms) => ({ texto: mesYAnio(new Date(ms).toISOString()), x: enEje(ms) })),
  };
}

export type Relicitacion = "ya" | "luego" | "pasada";

/** En qué punto está la ventana en la que se espera el nuevo concurso. */
export function relicitacionDe(
  { relicitacion_desde: desde, relicitacion_hasta: hasta }: ContratoCartera,
  hoy: string,
): Relicitacion | null {
  if (!desde || !hasta) return null;
  if (hoy < desde) return "luego";
  return hoy <= hasta ? "ya" : "pasada";
}

export const haTerminado = ({ fecha_fin_efectiva: fin }: ContratoCartera, hoy: string) => fin != null && fin < hoy;

/**
 * Hay que moverse: el nuevo concurso se espera ya, o debería haber salido, y
 * nadie lo ha preparado. Sigue pidiéndose hasta que el contrato termina: son
 * los mismos que la API cuenta como «sin renovación preparada».
 */
export const pideRenovacion = (contrato: ContratoCartera, hoy: string) =>
  ["ya", "pasada"].includes(relicitacionDe(contrato, hoy) ?? "") &&
  !haTerminado(contrato, hoy) &&
  contrato.renovacion_pursuit_id == null;

/** Los vivos por fecha de fin, los que no la tienen y, al final, los ya terminados. */
export function ordenarContratos(contratos: readonly ContratoCartera[], hoy: string): ContratoCartera[] {
  const grupo = (contrato: ContratoCartera) =>
    haTerminado(contrato, hoy) ? 2 : contrato.fecha_fin_efectiva == null ? 1 : 0;
  return [...contratos].sort(
    (a, b) =>
      grupo(a) - grupo(b) || (a.fecha_fin_efectiva ?? "").localeCompare(b.fecha_fin_efectiva ?? "") || a.id - b.id,
  );
}

export interface Barra {
  /** En % del carril. Sin fecha de inicio, desde hoy: lo anterior no se sabe. */
  desde: number;
  hasta: number;
  /** En px: a más importe, más grueso. */
  grosor: number;
  concurso: { desde: number; hasta: number } | null;
}

/** `null` sin fecha de fin: no hay hasta dónde dibujar. */
export function barraDe(contrato: ContratoCartera, eje: Eje, importeMayor: number): Barra | null {
  const { fecha_inicio, fecha_fin_efectiva, relicitacion_desde, relicitacion_hasta, importe_adjudicado } = contrato;
  if (!fecha_fin_efectiva) return null;
  const hasta = eje.x(fecha_fin_efectiva);
  const concurso =
    relicitacion_desde && relicitacion_hasta
      ? { desde: eje.x(relicitacion_desde), hasta: eje.x(relicitacion_hasta) }
      : null;
  return {
    desde: Math.min(fecha_inicio ? eje.x(fecha_inicio) : eje.hoy, hasta),
    hasta,
    grosor:
      importeMayor > 0 ? Math.max(GROSOR_MIN, ((importe_adjudicado ?? 0) / importeMayor) * GROSOR_MAX) : GROSOR_MIN,
    // Entera fuera del eje se quedaría en una raya pegada al borde.
    concurso: concurso && concurso.hasta > concurso.desde ? concurso : null,
  };
}

/**
 * Las dos líneas de la cabecera y la frase de debajo. Cuántos hay vivos lo dice
 * el resumen de la API (`null` si no llegó); de la lista, que viene entera, solo
 * se toma cuál acaba antes.
 */
export function cabeceraContratos(
  vivos: number | null,
  contratos: readonly ContratoCartera[],
  hoy: string,
): { primera: string; segunda: string | null; espera: boolean; detalle: string | null } {
  const primera =
    vivos == null
      ? "Contratos en ejecución."
      : vivos === 0
        ? "Ningún contrato vivo."
        : vivos === 1
          ? "1 contrato vivo."
          : `${vivos} contratos vivos.`;
  const antes = ordenarContratos(contratos, hoy).find((c) => c.fecha_fin_efectiva && !haTerminado(c, hoy));
  if (!antes) return { primera, segunda: null, espera: false, detalle: null };

  const uno = vivos === 1;
  // El día y no los meses que quedan: la API los resta por calendario, y del 31
  // de diciembre al 1 de enero le sale «1 mes».
  const fin = fechaCorta(antes.fecha_fin_efectiva!);
  const concurso = antes.renovacion_pursuit_id
    ? "Su renovación ya está en marcha."
    : {
        ya: "Su nuevo concurso se espera ya.",
        luego: `Su nuevo concurso se espera desde ${mesYAnio(antes.relicitacion_desde ?? hoy)}.`,
        pasada: "Su nuevo concurso ya debería haber salido.",
        ninguna: null,
      }[relicitacionDe(antes, hoy) ?? "ninguna"];
  const organo = antes.organo_contratacion ? `${uno ? "Es de" : "Es el de"} ${antes.organo_contratacion}.` : null;
  return {
    primera,
    segunda: uno ? `Acaba el ${fin}.` : `El primero acaba el ${fin}.`,
    espera: pideRenovacion(antes, hoy),
    detalle: [organo, concurso].filter(Boolean).join(" ") || null,
  };
}
