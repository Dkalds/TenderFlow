/**
 * Las cuentas de Método: qué dice cada cartel del camino, qué frase abre la banda y
 * cuándo caería cada tarea. Valen igual para lo guardado que para lo que se ensaya.
 */
import type { TareaPlantilla } from "@/hooks/use-plantilla-tareas";
import type { GuardarProgramacion } from "@/hooks/use-report-schedule";
import type { Schemas } from "@/lib/api-types";
import { diaISO, formatCompactCurrency, formatNumber, formatPartesDia } from "@/lib/utils";
import type { OfertaPulso } from "./personas";

/** Los pesos de la matriz y desde qué media recomienda ir. */
export interface Decision {
  pesos: Record<string, number>;
  umbral: number;
}

interface Frase {
  segunda: string;
  /** Pide algo de quien mira: en amarillo. */
  espera?: boolean;
}

export const decimal = (n: number) => formatNumber(n, "es-ES", { decimales: n % 1 ? 1 : 0 });

/* ── ¿Vas a por ella? ─────────────────────────────────────────────────── */

/** Qué parte de la decisión se lleva cada criterio: los pesos son relativos. */
export function partes(pesos: Record<string, number>): Record<string, number> {
  const total = Object.values(pesos).reduce((suma, peso) => suma + peso, 0);
  return Object.fromEntries(Object.entries(pesos).map(([criterio, peso]) => [criterio, total ? peso / total : 0]));
}

/** De uno en uno hasta cinco; quien ya los tenía en porcentajes sigue en porcentajes. */
export function escalaDe(pesos: Record<string, number>): { techo: number; paso: number } {
  return Math.max(...Object.values(pesos), 0) > 5 ? { techo: 100, paso: 5 } : { techo: 5, paso: 1 };
}

/** Cada oferta por su órgano y, si dos son del mismo, por su título: si no, serían la misma fila dos veces. */
export function nombresDe(ofertas: readonly Schemas["OfertaEfecto"][]): Record<number, string> {
  return Object.fromEntries(
    ofertas.map(({ pursuit_id, organo, titulo }) => [
      pursuit_id,
      organo && ofertas.filter((otra) => otra.organo === organo).length === 1 ? organo : titulo,
    ]),
  );
}

export function fraseDecision({ ofertas, puntuadas, pasan }: Schemas["EfectoPesos"]): Frase {
  if (!ofertas.length) return { segunda: "Ahora no tienes ninguna por decidir." };
  if (!puntuadas) {
    return {
      segunda: ofertas.length === 1 ? "La que espera está sin puntuar." : "Ninguna está puntuada.",
      espera: true,
    };
  }
  if (puntuadas === 1)
    return { segunda: pasan ? "La única puntuada pasaría hoy el corte." : "Hoy no pasaría ninguna." };
  return { segunda: `${pasan} de ${puntuadas} ${pasan === 1 ? "pasaría" : "pasarían"} hoy el corte.`, espera: true };
}

/* ── ¿Qué hay que hacer? ──────────────────────────────────────────────── */

const DIA_MS = 86_400_000;
/** Un título más largo no cabe en la frase que abre la banda. */
const LARGO_EN_TITULAR = 40;

/** De la primera que toca a la última; las que no llevan fecha, al final. */
export const enOrden = (tareas: readonly TareaPlantilla[]) =>
  [...tareas].sort((a, b) => (b.dias_antes_limite ?? -1) - (a.dias_antes_limite ?? -1));

/** El día en que caería una tarea y si nadie estaría para hacerla. */
export function caeEn(plazo: string, diasAntes: number): { semana: string; dia: string; festivo: boolean } {
  const fecha = new Date(Date.parse(`${plazo}T00:00:00Z`) - diasAntes * DIA_MS);
  return {
    semana: formatPartesDia(fecha, { weekday: "long", timeZone: "UTC" }),
    dia: formatPartesDia(fecha, { day: "numeric", month: "short", timeZone: "UTC" }),
    // shortcut: solo sábados y domingos, hasta que haya un calendario de festivos en la API
    festivo: [0, 6].includes(fecha.getUTCDay()),
  };
}

export interface Ejemplo {
  nombre: string;
  /** El día de la entrega, `AAAA-MM-DD`. */
  plazo: string;
}

/**
 * La oferta sobre la que se enseñan las fechas: la primera que cierra dejando sitio a
 * todas las tareas y, si ninguna lo deja, la que cierra más tarde.
 */
export function ofertaDeEjemplo(
  ofertas: readonly OfertaPulso[],
  tareas: readonly TareaPlantilla[],
  hoy = diaISO(),
): Ejemplo | null {
  const margen = Math.max(0, ...tareas.map(({ dias_antes_limite: dias }) => dias ?? 0));
  const desde = new Date(Date.parse(`${hoy}T00:00:00Z`) + margen * DIA_MS).toISOString().slice(0, 10);
  const candidatas = ofertas
    .flatMap(({ plazo, organo, titulo, status }) =>
      plazo && status !== "submitted"
        ? { nombre: organo ?? titulo, plazo: plazo.length > 10 ? diaISO(new Date(plazo)) : plazo }
        : [],
    )
    .filter(({ plazo }) => plazo >= hoy)
    .sort((a, b) => a.plazo.localeCompare(b.plazo));
  return candidatas.find(({ plazo }) => plazo >= desde) ?? candidatas.at(-1) ?? null;
}

export function fraseTareas(tareas: readonly TareaPlantilla[], ejemplo: Ejemplo | null): Frase {
  if (!tareas.length) return { segunda: "Cada una empieza con la lista en blanco.", espera: true };
  const conDia = tareas.flatMap(({ titulo, dias_antes_limite: dias }) => (dias == null ? [] : { titulo, dias }));
  if (ejemplo && conDia.length) {
    for (const { titulo, dias } of conDia) {
      const { semana, festivo } = caeEn(ejemplo.plazo, dias);
      const cual = titulo && titulo.length <= LARGO_EN_TITULAR ? titulo : "Una tarea";
      if (festivo) return { segunda: `${cual} cae en ${semana}.`, espera: true };
    }
    return { segunda: "Ninguna tarea cae en fin de semana." };
  }
  const antes = Math.max(0, ...conDia.map(({ dias }) => dias));
  return {
    segunda: antes
      ? `Empieza ${antes === 1 ? "un día" : `${antes} días`} antes de entregar.`
      : "Sus tareas nacen sin fecha.",
  };
}

/* ── ¿Cuánto cuenta? ──────────────────────────────────────────────────── */

/** Lo que hay en juego y lo que se cuenta como propio, con el reparto que da la API. */
export function fraseFases(porFase: Record<string, number>, porcentajes: Record<string, number>): Frase {
  const enJuego = Object.values(porFase).reduce((suma, importe) => suma + importe, 0);
  if (!enJuego) return { segunda: "Ahora no hay importes que contar." };
  const cuenta = Object.entries(porFase).reduce(
    (suma, [fase, importe]) => suma + (importe * (porcentajes[fase] ?? 0)) / 100,
    0,
  );
  return {
    segunda: `De ${formatCompactCurrency(enJuego)} en juego, cuenta con ${formatCompactCurrency(cuenta)}.`,
    espera: true,
  };
}

/** Solo las fases tocadas: otra persona puede haber cambiado las demás. La que vuelve a su valor de serie se suelta. */
export function fasesParaGuardar(
  guardadas: Record<string, number> | undefined,
  antes: Record<string, number>,
  ahora: Record<string, number>,
  deSerie: Record<string, number>,
): Record<string, number> {
  const salida = { ...guardadas };
  for (const [fase, valor] of Object.entries(ahora)) {
    if (valor === antes[fase]) continue;
    if (valor === deSerie[fase]) delete salida[fase];
    else salida[fase] = valor;
  }
  return salida;
}

/* ── ¿Quién se entera? ────────────────────────────────────────────────── */

/** Cuántas personas lo reciben: las elegidas o, sin elegir, quienes administran, si ya se sabe cuántas son. */
export const cuantosReciben = ({ destinatarios }: GuardarProgramacion, administran: number | undefined) =>
  destinatarios?.length ?? administran;

interface Renglon {
  cifra: number;
  texto: string;
  urge?: boolean;
}

/** Lo que contaría el correo, de lo que corre prisa a lo que ya pasó. Lo que está a cero no se cuenta. */
export function contarInforme(vista: Schemas["VistaInformeOut"], importe: (euros: number) => string): Renglon[] {
  const {
    vencen,
    dias_vencimiento: dias,
    abiertas,
    nuevas,
    ganadas,
    importe_ganado: ganado,
    perdidas,
    desiertas,
    presentadas_sin_resultado: sinResultado,
  } = vista;
  const renglones: Renglon[] = [
    { cifra: vencen, texto: vencen === 1 ? `cierra en ${dias} días` : `cierran en ${dias} días`, urge: true },
    { cifra: sinResultado, texto: `${sinResultado === 1 ? "presentada" : "presentadas"} sin resultado` },
    { cifra: abiertas, texto: abiertas === 1 ? "oferta abierta" : "ofertas abiertas" },
    { cifra: nuevas, texto: nuevas === 1 ? "nueva esta semana" : "nuevas esta semana" },
    { cifra: ganadas, texto: `${ganadas === 1 ? "ganada" : "ganadas"}${ganado ? `, por ${importe(ganado)}` : ""}` },
    { cifra: perdidas, texto: perdidas === 1 ? "perdida" : "perdidas" },
    { cifra: desiertas, texto: desiertas === 1 ? "desierta" : "desiertas" },
  ];
  return renglones.filter(({ cifra }) => cifra > 0);
}

/** Cómo va el año, que el correo cuenta antes que la semana. `null` si no hay nada que decir. */
export function contarAnio(vista: Schemas["VistaInformeOut"], importe: (euros: number) => string): string | null {
  const {
    anio,
    objetivo_eur: objetivo,
    ganado_anio_eur: ganado,
    ganadas_sin_importe: sinImporte,
    fin_previsto_eur: fin,
  } = vista;
  if (!objetivo && !ganado && !sinImporte && !fin) return null;
  const llevas = `En ${anio} llevas ${importe(ganado)}${objetivo ? ` de ${importe(objetivo)}` : ""}`;
  const aparte = sinImporte ? ` ${sinImporte} ${sinImporte === 1 ? "ganada" : "ganadas"} sin importe.` : "";
  return `${llevas}${fin ? ` y acabarías en ${importe(fin)}` : ""}.${aparte}`;
}

/**
 * Qué fue del último envío, para seguir una frase. Los códigos los escribe
 * `scheduler/jobs/informes_programados.py`; uno que no esté aquí sale tal cual.
 */
export function explicarEstado(estado: string): string {
  if (estado.startsWith("enviado:")) {
    const [salieron, total] = estado.slice("enviado:".length).split("/");
    return salieron === total
      ? `enviado a ${total} ${total === "1" ? "persona" : "personas"}.`
      : `enviado a ${salieron} de ${total}; los demás correos se rechazaron.`;
  }
  const FRASES: Record<string, string> = {
    vacio: "no se envió porque no había nada que contar.",
    sin_destinatarios: "no se envió porque nadie tenía correo.",
    fallido: "no salió, por un fallo del correo.",
  };
  return FRASES[estado] ?? estado;
}

export function fraseResumen(programacion: GuardarProgramacion, administran: number | undefined): Frase {
  const n = programacion.activo ? cuantosReciben(programacion, administran) : 0;
  if (n === undefined) return { segunda: "Lo reciben quienes administran." };
  if (!n) return { segunda: "Nadie recibe el resumen de la semana.", espera: true };
  return { segunda: n === 1 ? "Una persona recibe el resumen." : `${n} personas reciben el resumen.`, espera: true };
}
