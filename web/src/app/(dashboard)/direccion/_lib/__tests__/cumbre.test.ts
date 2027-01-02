/** La montaña: dónde cae cada contrato y qué frase le toca a cada año. */
import { describe, expect, it } from "vitest";

import type { Schemas } from "@/lib/api-types";
import {
  desdeCuando,
  enPalabras,
  escalaPara,
  fraccionDelAnio,
  fraseDelAnio,
  fraseDelAnioCerrado,
  levantarMontana,
  preguntaOfertas,
  rotulosDeMeses,
  siGanas,
  tonoEstrato,
  type Contrato,
  type Cumbre,
} from "../cumbre";

const contrato = (pursuit_id: number, importe_eur: number, fecha: string | null = null): Contrato => ({
  pursuit_id,
  titulo: `Oferta ${pursuit_id}`,
  importe_eur,
  fecha,
});
const cumbre = (extra: Partial<Cumbre> = {}): Cumbre => ({
  hoy: "2026-07-01",
  presentadas_despues: 0,
  presentadas_sin_importe: 0,
  fin_previsto_eur: 0,
  ...extra,
});
const objetivo = (ganado_eur: number, objetivo_eur: number | null) =>
  ({ anio: 2026, ganado_eur, objetivo_eur }) as Schemas["ObjetivoAnual"];
/** `formatCurrency` separa el símbolo con un espacio duro. */
const llano = (texto: string) => texto.replace(/\s/g, " ");

describe("levantarMontana", () => {
  it("apila lo ganado sin huecos, coloca cada contrato en su fecha y la bandera a su altura", () => {
    const m = levantarMontana(
      cumbre({ ganadas: [contrato(1, 100, "2026-01-01"), contrato(2, 300, "2026-07-01")] }),
      800,
    );
    expect(m.estratos.map(({ inicio }) => inicio)).toEqual([0, 1]);
    expect(m.estratos[1].suelo).toBeCloseTo(m.estratos[0].alto);
    expect(m.altoGanado).toBeCloseTo(m.altoObjetivo! / 2);
    expect(m.estratos[1].alto).toBeCloseTo(m.estratos[0].alto * 3);
  });

  it("sin fecha va al principio, y sin nada ganado no divide entre cero", () => {
    expect(levantarMontana(cumbre({ ganadas: [contrato(1, 100)] }), null).estratos[0].inicio).toBe(0);
    const vacia = levantarMontana(cumbre({ hoy: "2026-01-01" }), null);
    expect(vacia).toMatchObject({ estratos: [], ofertas: [], altoGanado: 0, altoObjetivo: null });
    expect(Number.isFinite(vacia.escala)).toBe(true);
  });

  it("junta las ofertas que no se podrían pulsar, y sus importes siguen sumando", () => {
    const presentadas = [contrato(1, 500), ...Array.from({ length: 10 }, (_, i) => contrato(10 + i, 10))];
    const { ofertas, resto } = levantarMontana(cumbre({ presentadas }), 1000);
    expect(ofertas.map(({ titulo, importe_eur, n }) => [titulo, importe_eur, n])).toEqual([
      ["Oferta 1", 500, 1],
      ["Otras 10 ofertas", 100, 10],
    ]);
    expect(resto).toEqual({ n: 0, importe: 0 });
  });

  it("una oferta enorme no aplasta el objetivo: las que no caben se cuentan aparte", () => {
    const presentadas = [contrato(1, 900), contrato(2, 800), contrato(3, 700)];
    const { ofertas, resto, altoObjetivo } = levantarMontana(cumbre({ presentadas }), 1000);
    expect(ofertas.map(({ pursuit_id }) => pursuit_id)).toEqual([1]);
    expect(resto).toEqual({ n: 2, importe: 1500 });
    expect(altoObjetivo).toBeCloseTo(410);
  });

  it("lo que cae bajo la cifra no la toca", () => {
    expect(escalaPara(1000, 1000)).toBeCloseTo(0.18);
    expect(escalaPara(1000, 0)).toBeCloseTo(0.41);
  });
});

describe("las frases", () => {
  const anio = (...args: Parameters<typeof fraseDelAnio>) => llano(fraseDelAnio(...args));

  it.each([
    [
      "por delante, pero sin llegar",
      300_000,
      400_000,
      { delta_eur: 50_000, fin_previsto_eur: 380_000 },
      "ganados de 400.000 €. Vas 50.000 € por delante de 2025, pero lo previsto te deja en 380.000 €.",
    ],
    [
      "por detrás y sin llegar",
      300_000,
      400_000,
      { delta_eur: -50_000, fin_previsto_eur: 380_000 },
      "ganados de 400.000 €. Vas 50.000 € por detrás de 2025 y lo previsto te deja en 380.000 €.",
    ],
    [
      "llegando",
      300_000,
      400_000,
      { delta_eur: 0, fin_previsto_eur: 400_000 },
      "ganados de 400.000 €. Vas igual que en 2025 y lo previsto te lleva a 400.000 €.",
    ],
    [
      "cumplido",
      400_000,
      400_000,
      { delta_eur: 10_000, fin_previsto_eur: 900_000 },
      "ganados de 400.000 €: objetivo cumplido. Vas 10.000 € por delante de 2025.",
    ],
    [
      "sin objetivo ni año pasado",
      300_000,
      null,
      { fin_previsto_eur: 380_000 },
      "ganados en 2026. Lo previsto te lleva a 380.000 €.",
    ],
    ["sin nada abierto", 300_000, null, { fin_previsto_eur: 300_000 }, "ganados en 2026."],
    ["en enero, sin nada que comparar", 0, 400_000, { delta_eur: 0 }, "ganados de 400.000 €."],
  ])("%s", (_caso, ganado, meta, extra, frase) => {
    expect(anio(objetivo(ganado, meta), cumbre(extra))).toBe(frase);
  });

  it.each([
    [
      "cumplido",
      500_000,
      400_000,
      0,
      100_000,
      "ganados de 400.000 € en 2026: objetivo cumplido. Ganaste 100.000 € más",
    ],
    [
      "sin llegar",
      300_000,
      400_000,
      100_000,
      -50_000,
      "ganados de 400.000 € en 2026. Faltaron 100.000 €. Ganaste 50.000 € menos",
    ],
  ])("un año cerrado, %s", (_caso, ganado, meta, falta_eur, delta_eur, frase) => {
    const pasado = { ...objetivo(ganado, meta), falta_eur };
    expect(llano(fraseDelAnioCerrado(pasado, cumbre({ delta_eur })))).toBe(`${frase} que en 2025.`);
  });

  it("un año cerrado sin objetivo ni con qué comparar solo dice de qué año es", () => {
    expect(fraseDelAnioCerrado(objetivo(300_000, null), cumbre())).toBe("ganados en 2026.");
  });

  it("sin base de cierres no dice en qué acabaría el año", () => {
    expect(anio(objetivo(300_000, 400_000), cumbre({ fin_previsto_eur: 380_000 }), true)).toBe("ganados de 400.000 €.");
  });

  it("pregunta por las que faltan y contesta con las marcadas", () => {
    const una = { ...contrato(1, 100_000), n: 1 };
    const pregunta = (...args: Parameters<typeof preguntaOfertas>) => llano(preguntaOfertas(...args));
    const cuatro = { n: 4, importe: 200_000 };
    expect(pregunta(cuatro, 300_000, 500_000, [])).toBe("Cuatro ofertas deciden el año. ¿Cuáles ganas?");
    // Ni ganándolas todas se llega: no deciden nada.
    expect(pregunta(cuatro, 300_000, 500_001, [])).toBe("Cuatro ofertas esperan resultado. ¿Cuáles ganas?");
    expect(pregunta({ ...cuatro, n: 1 }, 500_000, 500_000, [])).toBe("Una oferta espera resultado. ¿La ganas?");
    expect(pregunta(cuatro, 300_000, 500_000, [una])).toBe("Con esa, 400.000 €. Faltarían 100.000 €.");
    expect(pregunta(cuatro, 300_000, 500_000, [una, { ...una, n: 3 }])).toBe("Con esas, 500.000 €. ¡Llegas!");
    expect(pregunta(cuatro, 300_000, null, [{ ...una, n: 3 }])).toBe("Con esas, 400.000 €.");
    expect(siGanas(300_000, 200_000, [])).toEqual({ total: 300_000, falta: 0 });
  });

  it("desde cuándo esperan: con el año solo si no es este", () => {
    expect(desdeCuando("2026-05-01", 2026)).toBe(" desde mayo");
    expect(desdeCuando("2025-05-01", 2026)).toBe(" desde mayo de 2025");
    expect(desdeCuando(null, 2026)).toBe("");
    expect([enPalabras(3), enPalabras(11)]).toEqual(["tres", "11"]);
  });
});

describe("el calendario", () => {
  it("cuenta los días del año, también en bisiesto", () => {
    expect(fraccionDelAnio("2026-01-01")).toBe(0);
    expect(fraccionDelAnio("2028-12-31")).toBeCloseTo(365 / 366);
  });

  it.each(["2026-01-01", "2026-02-10", "2026-07-01", "2026-12-31"])("el %s ningún rótulo pisa a otro", (hoy) => {
    const rotulos = rotulosDeMeses(hoy);
    expect(rotulos.length).toBeGreaterThan(0);
    for (const [i, { x }] of rotulos.entries()) {
      expect(x).toBeLessThanOrEqual(96);
      if (i > 0) expect(x - rotulos[i - 1].x).toBeGreaterThanOrEqual(3);
    }
  });

  it("la tinta clara va en la mitad honda y la oscura en la cima", () => {
    expect([0, 0.49, 0.5, 1].map((posicion) => tonoEstrato(posicion).claro)).toEqual([true, true, false, false]);
  });
});
