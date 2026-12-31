/**
 * El primer día: la montaña del año pasado según lo publicado a tu NIF, y lo que
 * se dice de ella antes y después de fijar el objetivo. Igual que en `cumbre.ts`,
 * los importes y los objetivos de partida vienen del backend; aquí se colocan.
 */
import type { Schemas } from "@/lib/api-types";
import { formatNumber } from "@/lib/utils";
import { dinero, escalaPara, fraccionDelAnio } from "./cumbre";

export type AnioPublico = Schemas["AnioPublico"];
type Contrato = Schemas["ContratoPublico"];

export interface EstratoPublico {
  contrato: Contrato;
  importe: number;
  /** De 0 (1 de enero) a 1 (31 de diciembre). */
  inicio: number;
  suelo: number;
  alto: number;
}

export interface MontanaPublica {
  estratos: EstratoPublico[];
  /** Los contratos que no vienen uno a uno: van juntos, debajo. */
  altoResto: number;
  alto: number;
  altoObjetivo: number | null;
}

/** Hasta aquí llega la pregunta: lo que empiece antes tiene que caber debajo. */
const BAJO_LA_PREGUNTA = 0.56;

export function levantarAnioPublico(anio: AnioPublico, objetivo: number | null): MontanaPublica {
  const contratos = (anio.muestra ?? []).flatMap((contrato) =>
    contrato.importe_eur ? [{ contrato, importe: contrato.importe_eur, inicio: fraccionDelAnio(contrato.fecha) }] : [],
  );
  const resto = Math.max(0, anio.importe_eur - contratos.reduce((total, c) => total + c.importe, 0));
  // Con el mayor de los objetivos propuestos: elegir uno sube la bandera, no mueve la montaña.
  const techo = Math.max(1, anio.importe_eur, objetivo ?? 0, ...(anio.objetivos ?? []).map((o) => o.importe_eur));
  const escala = escalaPara(
    techo,
    resto + contratos.filter((c) => c.inicio < BAJO_LA_PREGUNTA).reduce((total, c) => total + c.importe, 0),
  );
  let suelo = resto;
  const estratos = contratos.map((c) => {
    const estrato = { ...c, suelo: suelo * escala, alto: c.importe * escala };
    suelo += c.importe;
    return estrato;
  });
  return {
    estratos,
    altoResto: resto * escala,
    alto: suelo * escala,
    altoObjetivo: objetivo == null ? null : objetivo * escala,
  };
}

const OPCION: Record<NonNullable<AnioPublico["objetivos"]>[number]["clave"], (anio: number) => string> = {
  igual: (anio) => `Como en ${anio}`,
  un_cuarto_mas: () => "Un 25 % más",
  doble: () => "El doble",
};

export function rotuloObjetivo(sugerido: NonNullable<AnioPublico["objetivos"]>[number], anio: number): string {
  return `${OPCION[sugerido.clave](anio)}, ${dinero(sugerido.importe_eur)}`;
}

/** Lo ganado el año pasado o, con objetivo, cuánto más es. */
export function frasePrimerDia(anio: AnioPublico, objetivo: number | null): string {
  if (objetivo == null) {
    const contratos = `${formatNumber(anio.contratos)} ${anio.contratos === 1 ? "contrato" : "contratos"}`;
    return `En ${anio.anio} ganaste ${dinero(anio.importe_eur)} en ${contratos}, según los datos públicos. Es la montaña que ves.`;
  }
  const mas = objetivo - anio.importe_eur;
  const guardado = `Objetivo guardado: ${dinero(objetivo)}`;
  // Los propuestos van redondeados: «como en 2025» no son 4.312 € menos.
  if (Math.abs(mas) < anio.importe_eur * 0.01) return `${guardado}, lo mismo que en ${anio.anio}.`;
  return `${guardado}. Son ${dinero(Math.abs(mas))} ${mas > 0 ? "más" : "menos"} que en ${anio.anio}.`;
}
