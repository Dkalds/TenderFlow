/** Los tramos que se piden una y otra vez, a un clic en el editor de cada columna. Funciones puras, sin React. */
import type { Magnitud } from "./catalogo";
import type { Tramo } from "./filtros";

type Atajos = readonly (readonly [string, Tramo])[];

const EUROS: Atajos = [
  ["100 mil € o más", [1e5, null]],
  ["500 mil € o más", [5e5, null]],
  ["1 M € o más", [1e6, null]],
];

const ultimos = (hoy: number): Atajos => [
  ["Hoy", [hoy, null]],
  ["Últimos 7 días", [hoy - 7, null]],
  ["Último mes", [hoy - 30, null]],
];

const ATAJOS: Readonly<Record<Magnitud, Atajos | ((hoy: number) => Atajos)>> = {
  importe: EUROS,
  con_iva: EUROS,
  valor: EUROS,
  baja: [
    ["Hasta 5%", [null, 5]],
    ["Hasta 10%", [null, 10]],
    ["20% o más", [20, null]],
  ],
  lotes: [
    ["Sin lotes", [null, 0]],
    ["Con lotes", [1, null]],
  ],
  precio: [
    ["Menos de la mitad", [null, 49.99]],
    ["Solo precio", [100, null]],
  ],
  publicacion: ultimos,
  cambio: ultimos,
  llegada: ultimos,
  cierre: (hoy) => [
    ["Hoy", [null, hoy]],
    ["En 7 días", [null, hoy + 7]],
    ["En 15 días", [null, hoy + 15]],
    ["Con más de 15", [hoy + 16, null]],
  ],
  duracion: [
    ["Hasta 1 año", [null, 12]],
    ["2 años o más", [24, null]],
    ["4 años o más", [48, null]],
  ],
  inicio: (hoy) => [
    ["En 3 meses", [hoy, hoy + 90]],
    ["En 6 meses", [hoy, hoy + 180]],
    ["Más tarde", [hoy + 181, null]],
  ],
  fin: (hoy) => [
    ["En 1 año", [null, hoy + 365]],
    ["En 2 años", [null, hoy + 730]],
    ["Más tarde", [hoy + 731, null]],
  ],
  score: [
    ["75 o más", [75, null]],
    ["50 o más", [50, null]],
  ],
};

export function atajosDe(m: Magnitud, hoy: number): Atajos {
  const atajos = ATAJOS[m];
  return typeof atajos === "function" ? atajos(hoy) : atajos;
}
