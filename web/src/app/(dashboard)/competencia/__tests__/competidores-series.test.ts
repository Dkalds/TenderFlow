/**
 * Las series del reparto del mercado (`_hooks/competidores-series.ts`): qué entra
 * en «Otras», cuándo una cifra es parcial y qué pasa con una empresa sin el dato.
 * El orden por importe y por adjudicaciones lo fija `use-competidores-view.test.ts`.
 */
import { describe, it, expect } from "vitest";

import {
  MONTH_LABELS,
  buildConcentracion,
  buildDuelo,
  buildEstacionalidad,
  buildReparto,
  cuotaDe,
  escalasRanking,
  mesPico,
  ordenarPorMetrica,
  resolverAbierta,
  resolverRival,
} from "../_hooks/competidores-series";

import { ACME, BETA, GAMMA, competitor } from "./competidores-fixtures";

const MERCADO = [ACME, BETA, GAMMA];

it("ordenarPorMetrica no muta la lista de entrada", () => {
  const items = [GAMMA, ACME];
  ordenarPorMetrica(items, "importe");
  expect(items[0]).toBe(GAMMA);
});

describe("cuotaDe", () => {
  it.each([
    ["por importe es la cuota que manda la API, sin recalcular", "importe", 999, 40],
    ["por adjudicaciones es su recuento sobre el total del ámbito", "count", 50, 20],
    // Dividir por la suma de lo recibido daría la cuota entre los 100 primeros.
    ["sin total del ámbito no hay cuota por adjudicaciones", "count", null, null],
    ["con un total de cero, tampoco", "count", 0, null],
  ] as const)("%s", (_, metrica, total, cuota) => {
    expect(cuotaDe(ACME, metrica, total)).toBe(cuota);
  });
});

describe("buildConcentracion", () => {
  const totales = { totalAdjudicaciones: 50, totalEmpresas: 3 };

  it("suma las cuotas de la API de las primeras por importe, o solo de las n primeras", () => {
    expect(buildConcentracion(MERCADO, "importe", totales)).toEqual({ pct: 64, n: 3, parcial: false });
    expect(buildConcentracion(MERCADO, "importe", totales, 2)).toEqual({ pct: 56, n: 2, parcial: false });
  });

  it("por adjudicaciones, los recuentos sobre el total del ámbito", () => {
    // 10 + 7 + 4 = 21 de 50.
    expect(buildConcentracion(MERCADO, "count", totales)).toEqual({ pct: 42, n: 3, parcial: false });
  });

  it("con la lista recortada es parcial por importe, pero no por adjudicaciones", () => {
    // La lista llega ordenada por adjudicaciones: solo la primera por importe
    // puede haberse quedado fuera del corte.
    const recortada = { totalAdjudicaciones: 50, totalEmpresas: 214 };
    expect(buildConcentracion(MERCADO, "importe", recortada).parcial).toBe(true);
    expect(buildConcentracion(MERCADO, "count", recortada).parcial).toBe(false);
  });

  it("sin competidores, o por adjudicaciones sin total del ámbito, no hay cifra", () => {
    expect(buildConcentracion([], "importe", totales)).toEqual({ pct: null, n: 0, parcial: false });
    expect(buildConcentracion(MERCADO, "count", { totalAdjudicaciones: null, totalEmpresas: 3 }).pct).toBeNull();
  });
});

describe("buildReparto", () => {
  const totales = { totalAdjudicaciones: 50, totalEmpresas: 10 };

  it("las primeras con nombre, marcada la abierta, y el resto del mercado en un solo tramo", () => {
    const tramos = buildReparto(MERCADO, "importe", totales, "Beta Consulting", 2);
    expect(tramos.map((t) => [t.nombre, t.pct, t.esOtros, t.seleccionado])).toEqual([
      ["Acme Sistemas", 40, false, false],
      ["Beta Consulting", 16, false, true],
      // El resto hasta 100, no la suma de lo recibido (Gamma, 8 %).
      ["Otras 8 empresas", 44, true, false],
    ]);
  });

  it("sin resto no hay tramo «Otras»", () => {
    const dos = [
      competitor({ nombre: "A", cuota: 60, importe: 6 }),
      competitor({ nombre: "B", cuota: 40, importe: 4 }),
    ];
    const tramos = buildReparto(dos, "importe", { totalAdjudicaciones: 2, totalEmpresas: 2 }, null);
    expect(tramos.map((t) => t.nombre)).toEqual(["A", "B"]);
  });

  it("por adjudicaciones sin total del ámbito, o sin competidores, no dibuja nada", () => {
    expect(buildReparto(MERCADO, "count", { totalAdjudicaciones: null, totalEmpresas: 10 }, null)).toEqual([]);
    expect(buildReparto([], "importe", totales, null)).toEqual([]);
  });
});

describe("meses del año", () => {
  it("rellena los doce meses aunque solo llegue uno, y sin datos no hay serie", () => {
    // Saltarse un mes sin datos desplazaría el eje: diciembre aparecería pegado a marzo.
    const serie = buildEstacionalidad([{ mes: 3, count: 4, importe: 900 }]);
    expect(serie.map((p) => p.mes)).toEqual(MONTH_LABELS);
    expect(serie).toHaveLength(12);
    expect(serie[2]).toEqual({ mes: "Mar", count: 4, importe: 900 });
    expect(serie[0]).toEqual({ mes: "Ene", count: 0, importe: 0 });
    expect(buildEstacionalidad(undefined)).toEqual([]);
    expect(buildEstacionalidad([])).toEqual([]);
  });

  it("el pico es el mes con más adjudicaciones; sin actividad no hay", () => {
    const serie = buildEstacionalidad([
      { mes: 3, count: 4, importe: 1 },
      { mes: 12, count: 9, importe: 1 },
    ]);
    expect(mesPico(serie)).toEqual({ indice: 11, count: 9 });
    expect(mesPico([])).toBeNull();
    expect(mesPico(buildEstacionalidad([{ mes: 1, count: 0, importe: 0 }]))).toBeNull();
  });
});

describe("escalasRanking", () => {
  it.each([
    ["el máximo de cada medida entre las filas visibles", MERCADO, { cuota: 40, baja: 20, ofertas: 3.5 }],
    // Un máximo de 0 pintaría barras vacías, como si se hubiera medido.
    ["una medida que ninguna fila trae no tiene escala", [GAMMA], { cuota: 8, baja: null, ofertas: null }],
    ["sin filas no hay escalas", [], { cuota: null, baja: null, ofertas: null }],
  ])("%s", (_, filas, escalas) => {
    expect(escalasRanking(filas)).toEqual(escalas);
  });
});

describe("buildDuelo", () => {
  const filaDe = (duelo: ReturnType<typeof buildDuelo>, clave: string) => duelo.find((f) => f.clave === clave)!;
  const conBeta = buildDuelo(ACME, BETA);
  const conGamma = buildDuelo(ACME, GAMMA);

  it("ocho medidas, en el mismo orden para las dos", () => {
    expect(conBeta.map((f) => f.clave)).toEqual([
      "cuota",
      "count",
      "importe_medio",
      "baja_media",
      "ofertas_medias",
      "pct_monopolio",
      "n_organos",
      "pct_top_organo",
    ]);
  });

  it("cada barra va a escala del mayor de los dos, y en un empate ninguna destaca", () => {
    const count = filaDe(conBeta, "count");
    expect(count).toMatchObject({ a: 10, b: 4, pctA: 100, pctB: 40, mayorA: true, mayorB: false });
    const empate = filaDe(conBeta, "importe_medio");
    expect(empate).toMatchObject({ pctA: 100, pctB: 100, mayorA: false, mayorB: false });
  });

  it("un 0 medido es un dato, pero una medida ausente sale `null`", () => {
    expect(filaDe(conBeta, "pct_monopolio")).toMatchObject({ a: 10, b: 0, pctB: 0 });
    // «0 % de baja» afirmaría que Gamma gana a precio de salida.
    const baja = filaDe(conGamma, "baja_media");
    expect(baja).toMatchObject({ a: 20, b: null, pctA: 100, pctB: 0, mayorA: false, mayorB: false });
  });

  it.each(["importe_medio", "n_organos", "pct_top_organo"])(
    "el 0 por defecto que manda el backend en %s es ausencia",
    (clave) => expect(filaDe(conGamma, clave).b).toBeNull(),
  );
});

describe("resolverAbierta", () => {
  it.each([
    ["sin elegir ninguna, la primera del ranking", MERCADO, null, false, ACME],
    ["la elegida, si sigue en la lista", MERCADO, "Beta Consulting", false, BETA],
    ["si la elegida ya no está (cambió el ámbito), vuelve a la primera", MERCADO, "Fantasma SL", false, ACME],
    ["cerrado es cerrado: no reabre la primera", MERCADO, null, true, null],
    ["sin competidores no hay nada que abrir", [], null, false, null],
  ])("%s", (_, ordenados, elegida, cerrado, abierta) => {
    expect(resolverAbierta(ordenados, elegida, cerrado)).toBe(abierta);
  });
});

describe("resolverRival", () => {
  it.each([
    ["la empresa pedida, si está en los datos", "Beta Consulting", ACME, BETA],
    ["nadie se compara consigo misma", "Acme Sistemas", ACME, null],
    ["sin rival no hay cara a cara", null, ACME, null],
    ["sin perfil abierto, tampoco", "Beta Consulting", null, null],
    ["con un rival que ya no está, tampoco", "Fantasma SL", ACME, null],
  ])("%s", (_, rival, abierta, esperado) => {
    expect(resolverRival(MERCADO, rival, abierta)).toBe(esperado);
  });
});
