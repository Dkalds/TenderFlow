/** CU-23. Qué recuentos se piden para los filtros y cómo se dice una respuesta en su titular. */
import { describe, expect, it } from "vitest";
import {
  comparar,
  fraseDeBajas,
  parteDe,
  tantoPorCiento,
  titularListado,
  titularRanking,
  titularVencen,
} from "../_lib/frases";
import { peticionDeCriba, recuentos, sueltas } from "../_lib/pasos";

const FICHA = { tecnologias: ["SAP"], sector: "defensa", baja_min: 40 } as const;
const ficha = () => ({ ...FICHA, tecnologias: [...FICHA.tecnologias] });

describe("los recuentos de los filtros", () => {
  it("se pide lo que deja cada filtro menos el último, que ya es el total", () => {
    const { ficha: dibujada, pasos } = peticionDeCriba(ficha(), 3);
    expect(dibujada).toEqual(ficha());
    expect(pasos).toEqual([{ tecnologias: ["SAP"] }, { tecnologias: ["SAP"], sector: "defensa" }]);
    expect(recuentos(ficha(), 3, [1204, 64])).toEqual([1204, 64, 3]);
  });

  it("con cero, además, los que habría sin cada uno; un cero que sigue en cero no se ofrece", () => {
    const { pasos } = peticionDeCriba(ficha(), 0);
    expect(pasos).toEqual([
      { tecnologias: ["SAP"] },
      { tecnologias: ["SAP"], sector: "defensa" },
      { sector: "defensa", baja_min: 40 },
      { tecnologias: ["SAP"], baja_min: 40 },
    ]);
    expect(sueltas(ficha(), 0, [1204, 64, 0, 7]).map(({ chip, contratos }) => [chip.campos[0], contratos])).toEqual([
      ["sector", 7],
      ["baja_min", 64],
    ]);
    expect(sueltas(ficha(), 3, [1204, 64])).toEqual([]);
  });

  it("ordenar no vuelve a pedir el dibujo, salvo por lo que dibuja otra cosa o aparta a los dudosos", () => {
    const base = peticionDeCriba(ficha(), 3);
    expect(peticionDeCriba({ ...ficha(), orden: "importe" }, 3)).toEqual(base);
    expect(peticionDeCriba({ ...ficha(), orden: "vencimiento" }, 3).ficha).toMatchObject({ orden: "vencimiento" });
    expect(peticionDeCriba({ ...ficha(), orden: "baja" }, 3).ficha).toMatchObject({ orden: "baja" });
  });

  it("de un ranking solo se cuentan los filtros: no tiene contratos que dibujar", () => {
    const ranking = { tecnologias: ["SAP"], salida: "ranking_empresas" } as const;
    const pedida = peticionDeCriba({ ...ranking, tecnologias: ["SAP"] }, 0);
    expect(pedida.ficha).toBeNull();
    expect(pedida.pasos).toHaveLength(1);
    // Y de una suma, los contratos que suman.
    expect(peticionDeCriba({ tecnologias: ["SAP"], salida: "suma_adjudicado" }, 0).ficha).not.toBeNull();
  });

  it("lo que la API no contó queda en blanco, no en cero", () => {
    expect(recuentos(ficha(), 3, [1204])).toEqual([1204, null, 3]);
  });
});

describe("el titular", () => {
  it.each([
    [{ total: 0, dudosos: 2, condiciones: 3, conBaja: true }, "Ninguno cumple las tres.", "Dos están en duda."],
    [
      { total: 0, dudosos: 0, condiciones: 2, conBaja: false, haySalida: true },
      "Ninguno cumple las dos.",
      "Prueba a soltar una.",
    ],
    [{ total: 0, dudosos: 0, condiciones: 2, conBaja: false }, "Ninguno cumple las dos.", null],
    [{ total: 0, dudosos: 0, condiciones: 1, conBaja: false }, "Ninguno lo cumple.", null],
    [{ total: 1, dudosos: 1, condiciones: 2, conBaja: true }, "Uno cumple las dos.", "Uno está en duda."],
    [{ total: 64, dudosos: 1, condiciones: 2, conBaja: false }, "64 contratos.", "Uno más está en duda."],
    [{ total: 1, dudosos: 0, condiciones: 1, conBaja: false }, "1 contrato.", null],
  ])("de una lista: %o", (listado, primera, segunda) => {
    expect(titularListado(listado)).toMatchObject({ primera, segunda });
  });

  it("de lo que vence y de un ranking", () => {
    expect(titularVencen(1, 2, "de aquí a junio")).toMatchObject({
      primera: "1 contrato vence",
      segunda: "de aquí a junio.",
    });
    expect(titularVencen(0, 0, "de aquí a junio").primera).toBe("Ningún contrato vence");
    // Con alguno en duda no se puede decir que no vence ninguno.
    expect(titularVencen(0, 2, "de aquí a junio")).toMatchObject({
      primera: "Ninguno vence con seguridad de aquí a junio.",
      segunda: "Dos están en duda.",
    });
    const primeros = { primero: "SIRT", otro: "El Corte Inglés", medida: "contratos", verbo: "gana" } as const;
    expect(titularRanking(primeros)).toMatchObject({
      primera: "SIRT gana más veces.",
      segunda: "El Corte Inglés, más dinero.",
    });
    expect(titularRanking({ ...primeros, medida: "importe", otro: null })).toMatchObject({
      primera: "SIRT gana más dinero.",
      segunda: null,
    });
  });

  it("dice sobre cuántos se ha podido mirar la baja, y cuánto faltó", () => {
    const texto = (...args: Parameters<typeof fraseDeBajas>) => fraseDeBajas(...args)?.replace(/\u00a0/g, " ");
    expect(texto({ n: 64, comprobados: 48, total: 0, cercano: 26.4 })).toMatch(
      /^De 64 contratos que cumplen lo demás, el que más se acerca sin dudas se quedó en el 26,4 ?%\.$/,
    );
    expect(texto({ n: 64, comprobados: 48, total: 3, cercano: null })).toBe(
      "De 64 contratos que cumplen lo demás, 48 tienen una baja que se puede comprobar.",
    );
    expect(texto({ n: 64, comprobados: 0, total: 0, cercano: null })).toMatch(/ninguno tiene una baja/);
    expect(texto({ n: 1, comprobados: 1, total: 1, cercano: null })).toMatch(/su baja se puede comprobar/);
    expect(texto({ n: 1, comprobados: 0, total: 0, cercano: null })).toMatch(/no se puede comprobar/);
    expect(texto({ n: 1, comprobados: 1, total: 0, cercano: 12 })).toMatch(/y se quedó en el 12 ?%/);
    expect(texto({ n: 0, comprobados: 0, total: 0, cercano: null })).toBe("Ningún contrato cumple lo demás.");
    // Con cada punto por varios contratos no se sabe cuántos son: no se dice.
    expect(texto({ n: 5_000, comprobados: null, total: 3, cercano: null })).toBeUndefined();
  });

  it("compara dos años, y dice si uno solo pesa demasiado", () => {
    expect(comparar([106, 2026], [100, 2025])).toMatch(/^2026 queda un 6 ?% por encima de 2025\.$/);
    expect(comparar([90, 2026], [100, 2025])).toMatch(/por debajo de 2025/);
    expect(comparar([100.4, 2026], [100, 2025])).toBe("2026 y 2025 quedan casi igual.");
    expect(comparar([10, 2026], [0, 2025])).toBeNull();
    expect(comparar([0, 2026], [10, 2025])).toBeNull();
    expect(parteDe(60, 100)).toBe("más de la mitad");
    expect(parteDe(30, 100)).toBe("más de la cuarta parte");
    expect(parteDe(20, 100)).toBeNull();
    expect(tantoPorCiento(12.5)).toMatch(/12,5/);
  });
});
