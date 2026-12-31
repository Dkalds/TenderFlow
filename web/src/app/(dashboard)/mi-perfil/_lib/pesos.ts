/**
 * Las dimensiones del score, sus pesos por defecto y los repartos de un clic.
 *
 * Vive aparte del hook del formulario porque lo leen también las tarjetas, y
 * un módulo entra entero en el bundle de quien use cualquiera de sus exports.
 */

// Debe reflejar `settings.SCORING_WEIGHTS`: es el reparto que el backend
// aplica a quien no tiene perfil, y el que se ofrece al crear uno.
export const DEFAULT_WEIGHTS: Record<string, number> = {
  importe: 20,
  plazo: 15,
  competencia: 20,
  margen: 20,
  afinidad: 15,
  senal_tecnica: 10,
};

/**
 * F1.4 — penalizaciones con peso propio. **No son dimensiones**: no suman en
 * el 100, y su valor son los puntos que se restan cuando la oportunidad lleva
 * el flag. Refleja `organo_anula_frecuente` de `settings.SCORING_WEIGHTS`;
 * ponerla a 0 la apaga (`PENALTY_WEIGHT_KEYS` en `config/scoring_weights.py`).
 */
export const PENALIZACIONES: Record<string, number> = {
  organo_anula_frecuente: 8,
};

export function esPenalizacion(clave: string): boolean {
  return clave in PENALIZACIONES;
}

/** Una sola lista de rótulos para los pesos, la propuesta y la ficha. */
export const WEIGHT_LABELS: Record<string, string> = {
  importe: "Importe",
  plazo: "Plazo",
  competencia: "Competencia",
  margen: "Margen",
  afinidad: "Afinidad",
  senal_tecnica: "Señal técnica",
};

const reparto = (importe: number, plazo: number, competencia: number, margen: number, afinidad: number) => ({
  importe,
  plazo,
  competencia,
  margen,
  afinidad,
  senal_tecnica: 100 - importe - plazo - competencia - margen - afinidad,
});

/** Repartos de un clic. El primero es el global. */
export const REPARTOS: readonly { clave: string; nombre: string; pesos: Record<string, number> }[] = [
  { clave: "equilibrado", nombre: "Equilibrado", pesos: DEFAULT_WEIGHTS },
  { clave: "encaje", nombre: "Que encaje conmigo", pesos: reparto(10, 10, 15, 10, 45) },
  { clave: "grandes", nombre: "Contratos grandes", pesos: reparto(45, 10, 10, 10, 15) },
  { clave: "poca", nombre: "Poca competencia", pesos: reparto(10, 10, 45, 10, 15) },
  { clave: "margen", nombre: "Más margen", pesos: reparto(10, 10, 10, 45, 15) },
];

const dimensiones = (w: Record<string, number>) => Object.entries(w).filter(([clave]) => !esPenalizacion(clave));

/** El reparto de un clic que está puesto, o "" si se ha movido a mano. */
export function repartoActivo(w: Record<string, number>): string {
  const activo = REPARTOS.find(({ pesos }) => dimensiones(w).every(([clave, peso]) => pesos[clave] === peso));
  return activo?.clave ?? "";
}

/** Suma de las dimensiones; las penalizaciones (F1.4) no cuentan en el 100. */
export function sumWeights(w: Record<string, number>): number {
  return dimensiones(w).reduce((total, [, peso]) => total + peso, 0);
}

export const PASO_PESO = 5;

/**
 * Sube o baja un peso cinco puntos y los compensa con otro, para que el reparto
 * siga sumando 100: al subir cede el que más tiene; al bajar gana el que menos.
 * Devuelve `null` si no se puede. La afinidad no llega a 100 porque sin palabras
 * esa dimensión se omite, y no quedaría ninguna otra entre la que repartirla.
 */
export function moverPeso(w: Record<string, number>, clave: string, signo: 1 | -1): Record<string, number> | null {
  const siguiente = (w[clave] ?? 0) + signo * PASO_PESO;
  if (siguiente < 0 || siguiente > (clave === "afinidad" ? 95 : 100)) return null;
  const otras = dimensiones(w).filter(
    ([otra, peso]) => otra !== clave && (signo < 0 ? otra !== "afinidad" || peso < 95 : peso >= PASO_PESO),
  );
  if (otras.length === 0) return null;
  const [[compensa]] = otras.sort(([, a], [, b]) => signo * (b - a));
  return { ...w, [clave]: siguiente, [compensa]: w[compensa] - signo * PASO_PESO };
}

function mismosPesos(a: Record<string, number>, b: Record<string, number>): boolean {
  const claves = Object.keys(a);
  return claves.length === Object.keys(b).length && claves.every((clave) => a[clave] === b[clave]);
}

/** El reparto que se ve es el global, sin tocar. */
export function sonPesosGlobales(w: Record<string, number>): boolean {
  return mismosPesos(w, { ...DEFAULT_WEIGHTS, ...PENALIZACIONES });
}

/**
 * Pesos guardados → formulario, completando las dimensiones que falten con 0.
 *
 * Un perfil creado antes de que existiera una dimensión no la trae. Sin este
 * relleno, su fila no aparecería y el usuario no podría activarla nunca; con
 * el 0 explícito la ve, sabe que no está puntuando, y la suma sigue en 100.
 */
export function hydrateWeights(saved: Record<string, number> | null | undefined): Record<string, number> {
  if (!saved) return { ...DEFAULT_WEIGHTS, ...PENALIZACIONES };
  const ceros = Object.fromEntries(Object.keys(DEFAULT_WEIGHTS).map((k) => [k, 0]));
  // Una penalización ausente no se rellena con 0 como las dimensiones: el
  // backend aplica la global a quien no la trae, y rellenarla con 0 la
  // apagaría en silencio al guardar un perfil anterior a F1.4.
  return { ...ceros, ...PENALIZACIONES, ...saved };
}
