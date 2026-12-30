/** Cómo se escriben las cifras de Dirección: llegan hechas (ADR-014) y aquí ganan unidad, signo, tono y enlace. */
import { expect, it } from "vitest";

import {
  enlaceDeCorte,
  formatoDelta,
  formatoIntervalo,
  lineaComparacion,
  tonoDelta,
  type Tarjeta,
} from "../_lib/formato";

const linea = (extra: Partial<Tarjeta>) => lineaComparacion({ unidad: "pct", ...extra } as Tarjeta);

it("formatoDelta lleva siempre el signo y la unidad de la tarjeta", () => {
  expect(formatoDelta("pct", 0.12)).toBe("+12 pp");
  expect(formatoDelta("dias", -4.4)).toBe("−4 días");
  expect(formatoDelta("pct", 0)).toBe("±0 pp");
});

it("formatoIntervalo redondea a puntos enteros", () => {
  expect(formatoIntervalo(0.231, 0.882)).toBe("23–88 %");
});

it("tonoDelta: un ciclo que baja es mejor; una tasa que baja, peor", () => {
  expect(tonoDelta({ delta: -10, mejor_si: "baja" })).toBe("mejor");
  expect(tonoDelta({ delta: -0.1, mejor_si: "sube" })).toBe("peor");
  expect(tonoDelta({ delta: 0, mejor_si: "sube" })).toBe("igual");
  expect(tonoDelta({ delta: null, mejor_si: "sube" })).toBeNull();
});

it("una diferencia que no se distingue del azar no se pinta como mejora, y se dice con palabras", () => {
  const dudosa = { delta: 0.1, mejor_si: "sube", delta_concluyente: false } as const;
  const cifras = { valor: 0.4, anterior: 0.3, n_anterior: 9 };
  expect(tonoDelta(dudosa)).toBe("igual");
  expect(linea({ ...dudosa, ...cifras })).toBe("+10 pp frente a 30 % hace un año; con estos cierres puede ser azar");
  expect(tonoDelta({ ...dudosa, delta_concluyente: true })).toBe("mejor");
  expect(linea({ ...dudosa, ...cifras, delta_concluyente: true })).toBe("+10 pp frente a 30 % hace un año");
});

it("sin ventana no compara; sin base el año pasado, lo dice", () => {
  expect(linea({ valor: 0.4 })).toBeNull();
  expect(linea({ valor: 0.4, n_anterior: 2, anterior: null })).toBe("Hace un año, sin base: 2 oportunidades.");
  expect(linea({ valor: 0.4, n_anterior: 0, anterior: null })).toBe("Hace un año, sin base: ninguna oportunidad.");
  expect(linea({ depende_del_periodo: false })).toBe("Foto de hoy: no depende del periodo.");
});

it.each([
  ["organo", "Ayuntamiento de Soria", "/mercado?vista=organos&organo_q=Ayuntamiento%20de%20Soria"],
  ["tecnologia", "SAP", "/mercado?vista=tecnologias&tecnologia=SAP"],
  ["tramo_importe", "hasta_100k", null],
  ["organo", "sin clasificar", null],
] as const)("el corte %s «%s» enlaza a %s", (corte, clave, destino) => {
  expect(enlaceDeCorte(corte, clave)).toBe(destino);
});
