/**
 * Las paradas de Método, en el orden en que las vive una oferta. Son también su
 * fragmento en la URL: los enlaces con la pestaña antigua (`?tab=organizacion#pesos`)
 * siguen vivos en correos y marcadores, y la página los lleva a la nueva.
 */
export const PANELES_DE_METODO = ["pesos", "tareas", "probabilidades", "informe"] as const;

export type Parada = (typeof PANELES_DE_METODO)[number];

export const paradaDe = (ancla: string) => PANELES_DE_METODO.find((parada) => parada === ancla);
