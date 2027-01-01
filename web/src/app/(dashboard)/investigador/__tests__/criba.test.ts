/** La geometría de la criba: que cada contrato tenga su grano, que quepa y que ninguno caiga del lado que no es. */
import { describe, expect, it } from "vitest";
import {
  colocarEnEje,
  estadoDe,
  limiteQueDaAlguno,
  masCercano,
  visibles,
  xDeBaja,
  type MedidasEje,
} from "../_lib/bajas";
import { montonEn, partir, pila, ponerDunas, repartoPorSector, trazo } from "../_lib/criba";
import { punto } from "./datos";

describe("los montones", () => {
  it.each([1, 2, 7, 64, 731])("una pila de %i tiene esos granos, apoyados en el suelo", (n) => {
    const { granos, columnas } = pila(n, 0.6);
    expect(granos).toHaveLength(n);
    expect(Math.min(...granos.map((g) => g.y))).toBe(0);
    expect(Math.max(...granos.map((g) => Math.abs(g.x)))).toBeLessThanOrEqual(columnas / 2);
  });

  it("un montón no se sale de su hueco y enciende los señalados en el centro", () => {
    const { paso, base, centro, resto, baseSenalada } = montonEn(400, {
      ancho: 200,
      alto: 60,
      paso: 9,
      esbeltez: 0.45,
      senalados: 30,
    });
    expect(base).toBeLessThanOrEqual(200);
    expect(paso).toBeLessThan(9);
    expect([centro.length, resto.length]).toEqual([30, 370]);
    expect(baseSenalada).toBeLessThan(base);
  });

  it("con demasiados, cada grano vale por varios; uno señalado se sigue viendo", () => {
    const { cada, centro, resto } = montonEn(31_240, { ancho: 400, alto: 120, paso: 6, esbeltez: 0.45, senalados: 1 });
    expect(cada).toBe(50);
    expect(centro).toHaveLength(1);
    expect(centro.length + resto.length).toBe(Math.round(31_240 / 50));
  });

  it("el trazo pinta cada grano como un punto", () => {
    expect(
      trazo([
        { x: 1, y: 2.25 },
        { x: 3.04, y: 4 },
      ]),
    ).toBe("M1.0 2.3h0M3.0 4.0h0");
  });
});

describe("las dunas", () => {
  const medidas = { ancho: 1292, suelo: 210, paso: 5, esbeltez: 0.62, techo: () => 200 };

  it("van en su orden, sin pisarse, y encienden los que cumplen", () => {
    const { cada, dunas } = ponerDunas(
      [
        { nombre: "Defensa", contratos: 64, cumplen: 3 },
        { nombre: "Sanidad", contratos: 300 },
      ],
      medidas,
    );
    expect(cada).toBe(1);
    expect(dunas.map((d) => d.dato.nombre)).toEqual(["Defensa", "Sanidad"]);
    expect(dunas[0].encendidos).toHaveLength(3);
    expect(dunas[0].apagados).toHaveLength(61);
    expect(dunas[1].encendidos).toHaveLength(0);
    expect(dunas[0].cx + dunas[0].ancho / 2).toBeLessThanOrEqual(dunas[1].cx - dunas[1].ancho / 2 + 0.01);
    expect(dunas[0].rotulo.join(" ")).toBe("64 Defensa");
  });

  it("respetan el techo: antes de valer por varios se aprietan los granos", () => {
    const { cada, paso, dunas } = ponerDunas([{ nombre: "Sanidad", contratos: 900 }], {
      ...medidas,
      techo: () => 130,
    });
    expect(cada).toBe(1);
    expect(paso).toBeLessThan(5);
    expect(dunas[0].alto).toBeLessThanOrEqual(130);
  });

  it("si caben todas a la derecha del titular, empiezan ahí", () => {
    const { dunas } = ponerDunas([{ nombre: "Defensa", contratos: 20 }], { ...medidas, derecha: 620 });
    expect(dunas[0].cx - dunas[0].ancho / 2).toBeGreaterThanOrEqual(620);
  });

  it("sin datos no hay dunas", () => {
    expect(ponerDunas([], medidas).dunas).toEqual([]);
  });

  it("el nombre se parte entre palabras", () => {
    expect(partir("1.240 Administración general", 15)).toEqual(["1.240", "Administración", "general"]);
    expect(partir("12 Agua y energía", 15)).toEqual(["12 Agua y", "energía"]);
  });

  it("los sectores van de menos a más, y los organismos sin sector, al final", () => {
    const sectores = repartoPorSector([
      { sector: null, contratos: 5, cumplen: 0 },
      { sector: "sanidad", contratos: 90, cumplen: 1 },
      { sector: "educacion", contratos: 0, cumplen: 0 },
      { sector: "defensa", contratos: 12, cumplen: 0 },
    ]);
    expect(sectores.map((s) => s.nombre)).toEqual(["Defensa", "Sanidad", "Sin sector asignado"]);
    expect(repartoPorSector(undefined)).toEqual([]);
  });
});

const EJE: MedidasEje = {
  x0: 345,
  porPunto: 13,
  malla: 372,
  fondo: 443,
  sitioMalla: 92,
  sitioFondo: 62,
  apartados: { sinBaja: 75, sinRebaja: 245, ancho: 150 },
  celdas: [
    { hasta: 45, lado: 15 },
    { hasta: 130, lado: 10 },
    { hasta: Infinity, lado: 5 },
  ],
};
const conBajas = (...bajas: (number | null)[]) => bajas.map((baja_pct, i) => punto({ id_externo: `P${i}`, baja_pct }));

describe("el eje de las bajas", () => {
  it("un contrato cumple, no llega, está en duda o no publica la baja", () => {
    const limites = { min: 20, max: 50 };
    expect(estadoDe(punto({ baja_pct: 20 }), limites)).toBe("cumple");
    expect(estadoDe(punto({ baja_pct: 19.9 }), limites)).toBe("no");
    expect(estadoDe(punto({ baja_pct: 51 }), limites)).toBe("no");
    expect(estadoDe(punto({ baja_pct: 30, duda: "iva_desconocido" }), limites)).toBe("duda");
    expect(estadoDe(punto({ baja_pct: 10, duda: "iva_desconocido" }), limites)).toBe("sinDato");
    expect(estadoDe(punto({ baja_pct: null }), limites)).toBe("sinDato");
  });

  it("quien quizá no es de esa tecnología solo se dibuja si cumple la baja", () => {
    const posibles = [10, 30].map((baja_pct) => punto({ baja_pct, duda: "tecnologia_posible" }));
    expect(visibles(posibles, { min: 20, max: null })).toEqual([posibles[1]]);
  });

  it("ninguno cruza el límite, y los que cumplen caen al fondo", () => {
    const puntos = conBajas(5, 12, 19.5, 19.8, 19.9, 20, 20.1, 20.2, 42, null, 0);
    const limites = { min: 20, max: null };
    const { puntos: puestos } = colocarEnEje(puntos, limites, EJE);
    expect(puestos).toHaveLength(puntos.length);
    const corte = xDeBaja(20, EJE);
    for (const { estado, x, y, punto: p } of puestos) {
      if (estado === "cumple") {
        expect(x).toBeGreaterThanOrEqual(corte - 1);
        expect(y).toBeGreaterThan(EJE.malla);
      } else {
        expect(y).toBeLessThan(EJE.malla);
        if (p.baja_pct) expect(x).toBeLessThan(corte);
      }
    }
    // Sin baja y sin rebaja no tienen sitio en el eje: van en sus recipientes.
    const x = (baja: number | null) => puestos.find((p) => p.punto.baja_pct === baja)!.x;
    expect(Math.abs(x(null) - 75)).toBeLessThan(10);
    expect(Math.abs(x(0) - 245)).toBeLessThan(10);
  });

  it("dos en la misma baja no se pisan, y con muchos la celda se hace más pequeña", () => {
    const iguales = colocarEnEje(conBajas(...Array.from({ length: 12 }, () => 30)), { min: null, max: null }, EJE);
    expect(new Set(iguales.puntos.map(({ x, y }) => `${x},${y}`)).size).toBe(12);
    const muchos = colocarEnEje(
      conBajas(...Array.from({ length: 300 }, (_, i) => i % 60)),
      { min: 20, max: null },
      EJE,
    );
    expect(muchos.lado).toBe(5);
  });

  it.each([
    ["a lo ancho", EJE],
    ["en estrecho, sin recipientes", { ...EJE, apartados: undefined }],
  ])("aunque casi todos estén en la misma baja, ningún montón se sale de su sitio (%s)", (_, eje) => {
    const puntos = conBajas(...Array.from({ length: 2000 }, (_, i) => (i < 1400 ? 0 : i < 1800 ? 30 : i % 20)));
    const { puntos: puestos } = colocarEnEje(puntos, { min: 20, max: null }, eje);
    for (const { estado, y } of puestos) {
      if (estado === "cumple") expect(y).toBeGreaterThanOrEqual(EJE.fondo - EJE.sitioFondo - 5);
      else expect(y).toBeGreaterThanOrEqual(EJE.malla - EJE.sitioMalla - 5);
    }
  });

  it("un máximo también separa", () => {
    const { puntos } = colocarEnEje(conBajas(10, 24.9, 25.1, 40), { min: null, max: 25 }, EJE);
    const corte = xDeBaja(25, EJE);
    for (const { estado, x } of puntos) {
      if (estado === "cumple") expect(x).toBeLessThanOrEqual(corte + 1);
      else expect(x).toBeGreaterThan(corte);
    }
  });

  it("el más cercano no cuenta los dudosos, y dice qué límite daría alguno", () => {
    const puntos = [...conBajas(12, 26.4, 8), punto({ id_externo: "D", baja_pct: 38, duda: "iva_desconocido" })];
    const limites = { min: 40, max: null };
    expect(masCercano(puntos, limites)?.baja_pct).toBe(26.4);
    expect(limiteQueDaAlguno(puntos, limites)).toEqual({ min: 25, cuantos: 1 });
    // También puede estar más cerca por arriba.
    expect(masCercano(conBajas(2, 31), { min: 20, max: 30 })?.baja_pct).toBe(31);
    expect(limiteQueDaAlguno(conBajas(31), { min: 20, max: 30 })).toBeNull();
    expect(masCercano([], limites)).toBeNull();
    // Con ninguno por encima del 5 %, no hay límite redondo que ofrecer.
    expect(limiteQueDaAlguno(conBajas(2, 3), limites)).toBeNull();
    expect(limiteQueDaAlguno([], limites)).toBeNull();
  });
});
