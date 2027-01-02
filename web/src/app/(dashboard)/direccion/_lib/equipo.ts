/**
 * El reparto de Dirección › Equipo: un cubo por persona, del tamaño de las horas
 * que tiene, y dentro sus ofertas. Las horas, lo que le queda libre y qué oferta
 * va con quién vienen del backend (ADR-014); aquí se miden y se colocan.
 */
import type { Schemas } from "@/lib/api-types";
import { formatNumber } from "@/lib/utils";
import { enPalabras, mayuscula } from "./cumbre";

export type Proxima = Schemas["CargaProxima"];
export type Persona = Schemas["PersonaEnCarga"];
export type Oferta = Schemas["OfertaEnCarga"];

/** Una persona, o lo que no lleva nadie (`user_id: null`). */
export interface Columna {
  user_id: number | null;
  nombre: string;
  disponibles: number | null;
  libres: number | null;
  ofertas: Oferta[];
}

/** Lo que se pulsa: una oferta o, si son tan pequeñas que no se acertaría, varias juntas. */
export interface Bloque {
  clave: string;
  ofertas: Oferta[];
  horas: number;
  dias: number;
  /** Porcentaje del alto del dibujo. */
  alto: number;
}

/** Los 24 px de la diana mínima (WCAG 2.5.8) sobre los 320 px del dibujo en el móvil. */
export const ALTO_MINIMO = 7.5;
/** Con poco trabajo en total, una oferta de diez horas no llena la pantalla. */
const HORAS_MINIMAS = 120;
export const DIAS_URGENTE = 7;

export const nombreOferta = (oferta: Oferta) => oferta.cliente ?? oferta.titulo;
export const horas = (n: number) => `${formatNumber(n)} ${n === 1 ? "hora" : "horas"}`;
export const estaLibre = ({ disponibles, ofertas }: Columna) => (disponibles ?? 0) > 0 && ofertas.length === 0;

export function columnasDe({ personas, sin_asignar }: Proxima): Columna[] {
  const nadie: Columna = {
    user_id: null,
    nombre: "Sin asignar",
    disponibles: null,
    libres: null,
    ofertas: sin_asignar,
  };
  return sin_asignar.length > 0 ? [nadie, ...personas] : personas;
}

const suma = (ofertas: Oferta[]) => ofertas.reduce((total, oferta) => total + oferta.horas, 0);

/** Cuántas horas caben en el alto del dibujo: la misma vara para todos. */
export function horasDelDibujo(columnas: Columna[]): number {
  return Math.max(HORAS_MINIMAS, ...columnas.flatMap(({ disponibles, ofertas }) => [disponibles ?? 0, suma(ofertas)]));
}

export function bloquesDe(columna: Columna, total: number): Bloque[] {
  const bloque = (ofertas: Oferta[], clave: string | number): Bloque => ({
    clave: `${columna.user_id ?? "nadie"}:${clave}`,
    ofertas,
    horas: suma(ofertas),
    dias: Math.min(...ofertas.map(({ dias }) => dias)),
    alto: Math.max(ALTO_MINIMO, (suma(ofertas) / total) * 100),
  });
  const pequena = (oferta: Oferta) => (oferta.horas / total) * 100 < ALTO_MINIMO;
  const pequenas = columna.ofertas.filter(pequena);
  if (pequenas.length < 2) return columna.ofertas.map((oferta) => bloque([oferta], oferta.pursuit_id));
  return [
    ...columna.ofertas.filter((oferta) => !pequena(oferta)).map((oferta) => bloque([oferta], oferta.pursuit_id)),
    bloque(pequenas, "otras"),
  ];
}

export const nombreBloque = ({ ofertas }: Bloque) =>
  ofertas.length === 1 ? nombreOferta(ofertas[0]) : `Otras ${formatNumber(ofertas.length)}`;

/**
 * Si le cabe antes de su plazo lo dice el backend, oferta a oferta.
 *
 * shortcut: varias juntas se miran una a una y contra sus horas libres, así que dos
 * con el mismo cierre pueden no caber a la vez; pasarlo al backend si se agrupan más
 * que las muy pequeñas.
 */
export const cabe = ({ user_id, libres }: Persona, { ofertas, horas: suyas }: Bloque) =>
  ofertas.every(({ caben_en }) => caben_en.includes(user_id)) && (ofertas.length === 1 || (libres ?? 0) >= suyas);

/**
 * Lo primero que hay que repartir: lo que no lleva nadie y, si no, de quien va más
 * pasado, la oferta que más exceso le quita y cabe en otra persona; a igualdad, la
 * más pequeña.
 */
export function bloqueInicial(columnas: Columna[], personas: Persona[], total: number): string | undefined {
  const [nadieOPeor] = columnas
    .filter(({ ofertas }) => ofertas.length > 0)
    .sort((a, b) => Number(a.user_id != null) - Number(b.user_id != null) || (a.libres ?? 0) - (b.libres ?? 0));
  if (!nadieOPeor) return undefined;
  const bloques = bloquesDe(nadieOPeor, total);
  const exceso = -(nadieOPeor.libres ?? 0);
  if (exceso <= 0) return bloques[0].clave;
  const otros = personas.filter(({ user_id }) => user_id !== nadieOPeor.user_id);
  // De varias juntas, al menos lo que quita la mejor: sus ahorros se solapan y no se suman.
  const quita = ({ ofertas }: Bloque) => exceso - Math.min(...ofertas.map(({ faltarian }) => faltarian));
  const [mejor] = bloques
    .filter((bloque) => quita(bloque) > 0 && otros.some((persona) => cabe(persona, bloque)))
    .sort((a, b) => quita(b) - quita(a) || a.horas - b.horas);
  return (mejor ?? bloques[0]).clave;
}

export function cierra(dias: number): string {
  if (dias === 0) return "hoy";
  return dias === 1 ? "mañana" : `en ${formatNumber(dias)} días`;
}

/** Su trabajo cabe en estas semanas pero no llega a un plazo: el cubo no rebosa y hay que decirlo de otra forma. */
const noLlega = ({ disponibles, libres, ofertas }: Columna) => (libres ?? 0) < 0 && suma(ofertas) <= (disponibles ?? 0);

/** Cómo va cada quien, en dos palabras. */
export function estadoDe(columna: Columna): string {
  const { user_id, disponibles, libres, ofertas } = columna;
  if (user_id == null) return ofertas.length === 1 ? "1 oferta" : `${formatNumber(ofertas.length)} ofertas`;
  if (disponibles == null || libres == null) return "Faltan sus horas";
  if (noLlega(columna)) return `Faltan ${formatNumber(-libres)} h antes del plazo`;
  if (libres < 0) return `${formatNumber(-libres)} h de más`;
  if (estaLibre(columna)) return "Libre";
  if (disponibles === 0) return "No está";
  return libres === 0 ? "Al completo" : `${formatNumber(libres)} h libres`;
}

const sinTrabajo = ({ personas, sin_asignar }: Proxima) =>
  sin_asignar.length === 0 && personas.every(({ ofertas }) => ofertas.length === 0);

/** Nadie ha puesto sus horas: no se sabe a quién le sobra trabajo. */
export const sinHorasDeNadie = ({ personas }: Proxima) => personas.every(({ disponibles }) => disponibles == null);

/** Ni horas de nadie ni trabajo estimado: no hay cubos que dibujar. */
export const sinEmpezar = (proxima: Proxima) => sinTrabajo(proxima) && sinHorasDeNadie(proxima);

export function fraseEquipo(proxima: Proxima): string {
  const { personas, sin_asignar: sinAsignar, semanas } = proxima;
  if (sinEmpezar(proxima)) return "Aún no hay horas que repartir.";
  if (sinTrabajo(proxima)) return `No hay trabajo de ofertas en las próximas ${formatNumber(semanas)} semanas.`;
  const partes: string[] = [];

  const pasados = personas.filter(({ libres }) => libres != null && libres < 0);
  pasados.sort((a, b) => (a.libres ?? 0) - (b.libres ?? 0));
  const [peor, segundo] = pasados;
  const deMas = ({ libres }: Persona) => -(libres ?? 0);
  const sobran = (persona: Persona) => `${deMas(persona) === 1 ? "sobra" : "sobran"} ${horas(deMas(persona))}`;
  if (pasados.length > 2) {
    partes.push(`${mayuscula(enPalabras(pasados.length))} personas tienen más trabajo del que les cabe.`);
  } else if (segundo && pasados.some(noLlega)) {
    partes.push(`A ${peor.nombre} y a ${segundo.nombre} no les da tiempo a todo.`);
  } else if (segundo) {
    partes.push(
      `A ${peor.nombre} le ${sobran(peor)} de trabajo y a ${segundo.nombre}, ${formatNumber(deMas(segundo))}.`,
    );
  } else if (peor && noLlega(peor)) {
    partes.push(`A ${peor.nombre} le ${deMas(peor) === 1 ? "falta" : "faltan"} ${horas(deMas(peor))} antes del plazo.`);
  } else if (peor) {
    partes.push(`A ${peor.nombre} le ${sobran(peor)} de trabajo.`);
  } else if (personas.some(({ disponibles }) => disponibles != null)) {
    partes.push("Nadie va pasado.");
  } else {
    partes.push("Falta saber cuántas horas tiene cada persona.");
  }

  if (sinAsignar.length > 0) {
    const cuantas = mayuscula(enPalabras(sinAsignar.length));
    partes.push(sinAsignar.length === 1 ? "Una oferta no la lleva nadie." : `${cuantas} ofertas no las lleva nadie.`);
  }

  const libres = personas.filter(estaLibre).map(({ nombre }) => nombre);
  if (libres.length > 3) partes.push(`Hay ${enPalabras(libres.length)} personas libres.`);
  else if (libres.length > 1) partes.push(`${libres.slice(0, -1).join(", ")} y ${libres.at(-1)} están libres.`);
  else if (libres.length === 1) partes.push(`${libres[0]} está libre.`);
  return partes.join(" ");
}
