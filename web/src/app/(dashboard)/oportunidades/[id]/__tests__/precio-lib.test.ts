/**
 * Los precios que se pueden mirar y cómo se leen (CU-07, CU-44): el sitio de cada
 * uno en el río y la frase que lo cuenta.
 */
import { describe, expect, it } from "vitest";
import type { CosteOferta } from "@/hooks/use-pursuit-costes";
import type { Schemas } from "@/lib/api-types";
import {
  fondoDe,
  fraseDePrecio,
  masBarataQue,
  masCercana,
  nombreDeParada,
  paradasDe,
  perfilDeBajas,
  xDeBaja,
} from "../_lib/precio";
import { HILO } from "../_lib/rio-ficha";

const DISTRIBUCION: Schemas["HistoricalDistribution"] = {
  n: 40,
  p10_discount: 0.01,
  p25_discount: 0.04,
  p50_discount: 0.1,
  p75_discount: 0.14,
  p90_discount: 0.22,
  observed_interval: [0.01, 0.22],
};
const ESCENARIOS = {
  licitacion_id: "L",
  tender_amount_eur: 100_000,
  tender_amount_base: "sin_iva",
  sample_quality: "robusta",
  distribution: DISTRIBUCION,
  scenarios: [
    { name: "defensivo", discount: 0.04, price_eur: 96_000, basis: "" },
    { name: "central", discount: 0.1, price_eur: 90_000, basis: "" },
    { name: "competitivo", discount: 0.14, price_eur: 86_000, basis: "" },
  ],
} as Schemas["PriceScenariosResult"];
const margen = (origen: Schemas["MargenEscenario"]["origen"], precio_eur: number, baja: number | null) => ({
  origen,
  baja,
  precio_eur,
  margen_eur: precio_eur - 88_000,
  margen_pct: 0.01,
});
const COSTE = {
  presupuesto: { importe_eur: 100_000, base: "sin_iva", ambito: "expediente" },
  margenes: [
    margen("oferta_prevista", 92_000, 0.08),
    margen("central", 90_000, 0.1),
    margen("simulador", 95_000, 0.05),
    margen("simulador", 90_000, 0.1),
  ],
} as CosteOferta;

const leer = (paradas: ReturnType<typeof paradasDe>) =>
  paradas.map((parada) => [nombreDeParada(parada), parada.precio_eur, parada.margen_eur]);

describe("paradasDe", () => {
  it("van del más caro al más barato, y dos con el mismo precio son una", () => {
    expect(leer(paradasDe({ oferta: 92_000, coste: COSTE, escenarios: ESCENARIOS }))).toEqual([
      // La API no ha calculado el margen a ese precio: no se resta aquí.
      ["Defensivo", 96_000, null],
      ["Baja del 5%", 95_000, 7_000],
      ["Tu oferta prevista", 92_000, 4_000],
      ["Central", 90_000, 2_000],
      ["Competitivo", 86_000, null],
    ]);
  });

  it("una oferta guardada desde un escenario, sin sus céntimos, es la misma parada", () => {
    const [primera, ...resto] = paradasDe({ oferta: 96_000.4, coste: undefined, escenarios: ESCENARIOS });
    expect(nombreDeParada(primera)).toBe("Tu oferta prevista · Defensivo");
    expect(primera.baja).toBe(0.04);
    expect(resto).toHaveLength(2);
  });

  it.each([
    ["sin coste", undefined],
    // La API calcula la baja con el precio ya redondeado: se queda a un pelo del percentil.
    ["con coste", { ...COSTE, margenes: [margen("oferta_prevista", 108_222, 0.123396)] } as CosteOferta],
  ])("guardar un escenario en euros enteros no cambia con quién se compara (%s)", (_, coste) => {
    const distribucion = { ...DISTRIBUCION, p75_discount: 0.1234 };
    const escenarios = {
      ...ESCENARIOS,
      tender_amount_eur: 123_456,
      distribution: distribucion,
      scenarios: [{ name: "competitivo", discount: 0.1234, price_eur: 108_221.53, basis: "" }],
    } as Schemas["PriceScenariosResult"];
    const [parada, ...resto] = paradasDe({ oferta: 108_222, coste, escenarios });
    expect(resto).toEqual([]);
    expect(parada).toMatchObject({ baja: 0.1234, sitio: 0.1234 });
    expect(masBarataQue(parada.baja!, distribucion)).toBe("Más barata que 3 de cada 4.");
  });

  it("sin coste escrito quedan los escenarios, sin margen", () => {
    expect(leer(paradasDe({ oferta: null, coste: { ...COSTE, margenes: [] }, escenarios: ESCENARIOS }))).toEqual([
      ["Defensivo", 96_000, null],
      ["Central", 90_000, null],
      ["Competitivo", 86_000, null],
    ]);
  });

  it("sin constar el presupuesto sin IVA, la oferta se queda sin baja y sin sitio", () => {
    const coste = {
      presupuesto: { importe_eur: 100_000, base: "con_iva", ambito: "expediente" },
      margenes: [margen("oferta_prevista", 92_000, null)],
    } as CosteOferta;
    const escenarios = { ...ESCENARIOS, tender_amount_base: "con_iva" as const, distribution: null, scenarios: [] };
    const [parada] = paradasDe({ oferta: 92_000, coste, escenarios });
    expect(parada).toMatchObject({ baja: null, sitio: null, margen_eur: 4_000 });
    expect(masCercana([parada], 400, 0.26)).toBeUndefined();
  });
});

describe("masBarataQue", () => {
  it.each([
    [0.3, "Más barata que 9 de cada 10."],
    [0.13, "Más barata que la mitad."],
    [0.1, "Más barata que la mitad."],
    [0.005, "Más cara que 9 de cada 10."],
    [0, "Sin bajar del presupuesto."],
    [-0.02, "Por encima del presupuesto."],
  ])("con una baja de %s lee el percentil que ya ha pasado", (baja, frase) => {
    expect(masBarataQue(baja, DISTRIBUCION)).toBe(frase);
  });
});

describe("el río de las bajas", () => {
  it("es más ancho donde más se adjudica, y sin adjudicaciones es un hilo", () => {
    const ancho = perfilDeBajas(DISTRIBUCION, 0.26);
    expect(ancho(xDeBaja(0.12, 0.26))).toBeGreaterThan(ancho(xDeBaja(0.2, 0.26)));
    expect(ancho(xDeBaja(0.2, 0.26))).toBeGreaterThan(ancho(1340));
    expect(perfilDeBajas(null, 0.26)(600)).toBe(HILO);
  });

  it("con todo adjudicado al mismo precio sigue siendo dibujable", () => {
    const plana = {
      ...DISTRIBUCION,
      p10_discount: 0,
      p25_discount: 0,
      p50_discount: 0,
      p75_discount: 0,
      p90_discount: 0,
    };
    expect(perfilDeBajas(plana, 0.26)(150)).toBeCloseTo(HILO + 41, 0);
  });

  it("un coste muy por debajo no aplasta los precios", () => {
    const paradas = paradasDe({ oferta: null, coste: undefined, escenarios: ESCENARIOS });
    expect(fondoDe(paradas, DISTRIBUCION, 0.9)).toBe(0.26);
    expect(fondoDe(paradas, DISTRIBUCION, 0.35)).toBe(0.35);
    expect(masCercana(paradas, xDeBaja(0.11, 0.26), 0.26)?.precio_eur).toBe(90_000);
  });
});

describe("fraseDePrecio", () => {
  const paradas = paradasDe({ oferta: 92_000, coste: COSTE, escenarios: ESCENARIOS });
  const comun = {
    esLaOferta: false,
    distribucion: DISTRIBUCION,
    hayCoste: true,
    presupuesto: 100_000,
    cargando: false,
  };
  const frase = (cambios: Partial<Parameters<typeof fraseDePrecio>[0]>) => {
    const { primera, segunda, espera } = fraseDePrecio({ ...comun, parada: paradas[2], ...cambios });
    // El importe va con espacios duros.
    return [primera.replace(/\s/g, " "), segunda, espera];
  };

  it("con margen dice qué ganas y dónde caes entre las ganadoras", () => {
    expect(frase({})).toEqual(["A 92 mil € ganas 4 mil €.", "Más barata que 1 de cada 4.", false]);
  });
  it("por debajo del coste, avisa", () => {
    expect(frase({ parada: { ...paradas[2], margen_eur: -5_000 } })).toEqual([
      "A 92 mil € pierdes 5 mil €.",
      "Por debajo de tu coste.",
      true,
    ]);
  });
  it("sin margen dice cuánto bajas, y sin nada con qué comparar pide el coste", () => {
    expect(frase({ parada: paradas[0] })[0]).toBe("A 96 mil € bajas un 4,0%.");
    expect(frase({ parada: { ...paradas[0] }, esLaOferta: true, distribucion: null, hayCoste: false })).toEqual([
      "Tu oferta: 96 mil €.",
      "Falta tu coste para saber qué ganas.",
      true,
    ]);
  });
  it("sin ningún precio dice por qué, y mientras carga no afirma nada", () => {
    expect(frase({ parada: undefined, presupuesto: null })).toEqual([
      "Sin oferta prevista.",
      "No consta el presupuesto sin IVA.",
      true,
    ]);
    expect(frase({ parada: undefined })[1]).toBe("No hay adjudicaciones parecidas.");
    expect(frase({ parada: undefined, cargando: true })).toEqual(["Por cuánto ir.", null, false]);
  });
  it("si algo no cargó no dice que no exista", () => {
    const fallo = { fallo: true, presupuesto: null, distribucion: null, hayCoste: false };
    expect(frase({ ...fallo, parada: undefined })[1]).toBe("No se pudieron cargar los precios.");
    expect(frase({ ...fallo, parada: paradas[0], esLaOferta: true })).toEqual(["Tu oferta: 96 mil €.", null, false]);
  });
  it("sin una baja de la API no se compara con nadie", () => {
    expect(frase({ parada: { ...paradas[0], baja: null, margen_eur: null }, hayCoste: true })[1]).toBeNull();
  });
});
