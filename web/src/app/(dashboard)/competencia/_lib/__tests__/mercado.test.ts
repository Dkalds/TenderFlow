import { describe, expect, it } from "vitest";

import { EMPTY } from "@/lib/utils";

import { ACME, BETA, competitor, GAMMA, mercado, vencimiento } from "../../__tests__/competidores-fixtures";
import {
  bajasDe,
  escalonar,
  filasMercado,
  frasePymes,
  fraseUltimoMes,
  fraseVencen,
  type Segmento,
  tituloMercado,
  tituloSegmentos,
} from "../mercado";
import { empresasDe } from "../preguntas";

const plano = (texto: string | null) => texto?.replace(/\u00a0/g, " ");

describe("el mercado frente a antes", () => {
  const con = (importe_total: number, hhi: number) => mercado({ importe_total, hhi });

  it.each([
    ["crece y se reparte más", 2_500_000, 1856, "El mercado crece un 25% y se reparte más que en 2025."],
    ["cae y se reparte menos", 1_000_000, 4000, "El mercado cae un 50% y se reparte menos que en 2025."],
    ["sigue igual", 2_010_000, 2500, "El mercado sigue igual que en 2025."],
    // Por debajo de un 10 % el índice no ha cambiado.
    ["crece y se reparte igual", 2_500_000, 2400, "El mercado crece un 25% frente a 2025."],
  ])("%s", (_, importe, hhi, titulo) => {
    expect(tituloMercado(con(importe, hhi), "en 2025")).toBe(titulo);
  });

  it("sin periodo anterior no compara", () => {
    expect(tituloMercado(mercado({ anterior: null }), null)).toBe("El mercado, en cifras");
    expect(filasMercado(mercado({ anterior: null })).every((f) => f.antes === null && f.cambio === null)).toBe(true);
  });

  it("sin ningún importe publicado no da cuánto se mueve ni cómo se reparte", () => {
    const sin = con(0, 0);
    expect(tituloMercado(sin, "en 2025")).toBe("El mercado, en cifras");
    for (const rotulo of ["Adjudicado", "Concentración"])
      expect(filasMercado(sin).find((f) => f.rotulo === rotulo)).toMatchObject({ ahora: EMPTY, cambio: null });
  });

  it("la resta sale de las cifras redondeadas que se ven", () => {
    const filas = filasMercado(mercado({ hhi: 1856.4, baja_media: 15.04 }));
    const de = (rotulo: string) => filas.find((f) => f.rotulo === rotulo);
    expect(de("Adjudicado")?.cambio).toBe("+25%");
    expect(de("Contratos")).toMatchObject({ ahora: "25", antes: "30", cambio: "-5" });
    expect(de("Concentración")).toMatchObject({ ahora: "1856, reparto moderado", cambio: "-644" });
    expect(de("Baja media")).toMatchObject({ ahora: "15,0%", antes: "12,0%", cambio: "+3,0 puntos" });
  });

  it("la oferta única solo sale si consta en bastantes contratos", () => {
    const rotulos = (cobertura: number | null) =>
      filasMercado(mercado({ cobertura_ofertas_pct: cobertura })).map((f) => f.rotulo);
    expect(rotulos(null)).not.toContain("Con una sola oferta");
    expect(rotulos(20)).not.toContain("Con una sola oferta");
    expect(rotulos(64)).toContain("Con una sola oferta");
  });

  it("lo de antes pasa por los mismos mínimos que lo de ahora", () => {
    const anterior = { ...mercado().anterior!, comparables: 2, cobertura_ofertas_pct: 20 };
    const filas = filasMercado(mercado({ cobertura_ofertas_pct: 64, anterior }));
    const de = (rotulo: string) => filas.find((f) => f.rotulo === rotulo);
    expect(de("Baja media")).toMatchObject({ ahora: "15,0%", antes: null, cambio: null });
    expect(de("Con una sola oferta")).toMatchObject({ ahora: "27,0%", antes: null, cambio: null });
    // Y la media de dos contratos tampoco se da por la del mercado de ahora.
    expect(filasMercado(mercado({ comparables: 2 })).find((f) => f.rotulo === "Baja media")?.ahora).toBe(EMPTY);
  });

  it("las pymes se cuentan sobre los contratos que declaran el tamaño, y solo si son bastantes", () => {
    expect(frasePymes(mercado())).toBeNull();
    // Ninguno lo declara: el 0 de `pct_pyme` es un hueco, no un mercado sin pymes.
    expect(frasePymes(mercado({ pct_pyme: 0, pct_pyme_declaradas: null, cobertura_pyme_pct: 0 }))).toBe(
      "El tamaño de la empresa solo consta en el 0% de los contratos: no basta para decir cuánto ganan las pymes.",
    );
    expect(frasePymes(mercado({ pct_pyme: 18, pct_pyme_declaradas: 31, cobertura_pyme_pct: 58 }))).toBe(
      "Las pymes ganan el 31% de los contratos en los que consta el tamaño.",
    );
  });
});

describe("fraseUltimoMes", () => {
  const meses = [
    { mes: "2026-11", count: 8, importe: 1 },
    { mes: "2026-12", count: 6, importe: 1 },
    { mes: "2027-01", count: 0, importe: 0 },
  ];
  const con = (actividad: number[]) => {
    const data = mercado({ meses, competitors: [ACME, { ...BETA, actividad }] });
    return fraseUltimoMes(data, empresasDe(data, "importe"));
  };

  it("nombra a quien más se mueve en el último mes con contratos", () => {
    expect(con([0, 3, 0])).toBe("Beta firma 3 de los 6 contratos de diciembre.");
  });

  it("calla si nadie destaca o si el mes es entero suyo", () => {
    expect(con([5, 1, 0])).toBeNull();
    expect(con([0, 6, 0])).toBeNull();
    expect(fraseUltimoMes(mercado(), [])).toBeNull();
  });
});

it("fraseVencen cuenta los de más de un millón, y con el tope lleno dice «al menos»", () => {
  const de = (...importes: (number | null)[]) =>
    importes.map((importe_adjudicado, i) => vencimiento({ licitacion_id: `L${i}`, importe_adjudicado }));
  const opciones = { tope: 3, aLaVista: 2 };
  expect(fraseVencen(de(900_000, null), opciones)).toBe("Contratos que vencen en 12 meses.");
  expect(fraseVencen(de(2e6, 900_000), opciones)).toBe("En 12 meses vence 1 contrato de más de un millón.");
  expect(fraseVencen(de(3e6, 2e6, 1e6), opciones)).toBe(
    "En 12 meses vencen al menos 3 contratos de más de un millón. Estos son los 2 mayores.",
  );
  // Un acuerdo marco no es un contrato de nadie, pero ocupa sitio en el tope.
  const marco = { ...de(9e6)[0], sistema_contratacion: "marco" as const };
  expect(fraseVencen([marco, ...de(3e6, 2e6)], opciones)).toBe(
    "En 12 meses vencen al menos 2 contratos de más de un millón. Estos son los 2 mayores.",
  );
  expect(fraseVencen([marco, marco, ...de(3e6)], opciones)).toBe(
    "En 12 meses vence al menos 1 contrato de más de un millón. Estos son los 2 mayores.",
  );
  expect(fraseVencen([marco], opciones)).toBe("Contratos que vencen en 12 meses.");
});

describe("la línea de bajas", () => {
  const conBaja = (nombre: string, importe: number, baja_media: number) =>
    competitor({ nombre, importe, count: 9, comparables: 9, baja_media });
  const de = (competitors: ReturnType<typeof conBaja>[], elegida?: string) =>
    bajasDe(empresasDe(mercado({ competitors }), "importe"), elegida);

  it("dice quién más baja y quién menos, sin las que tienen pocos contratos", () => {
    const bajas = de([
      conBaja("Uno", 4, 12),
      conBaja("Dos", 3, 31),
      conBaja("Tres", 2, 8),
      conBaja("Cuatro", 1, 25),
      BETA,
    ]);
    expect(bajas?.titulo).toBe("Dos y Cuatro son quienes más bajan; Tres, quien menos.");
    expect(bajas?.lista.map((e) => e.nombre)).toEqual(["Tres", "Uno", "Cuatro", "Dos"]);
    expect(bajas?.hasta).toBe(40);
  });

  it("con menos de dos no hay nada que comparar", () => {
    expect(de([ACME, BETA, GAMMA])).toBeNull();
  });

  it("con muchas dibuja veinte, y la elegida siempre está", () => {
    const muchas = Array.from({ length: 30 }, (_, i) => conBaja(`Empresa ${i}`, 100 - i, 10 + i / 10));
    const bajas = de(muchas, "Empresa 25");
    expect(bajas?.lista).toHaveLength(20);
    expect(bajas?.lista.map((e) => e.nombre)).toContain("Empresa 25");
  });

  it("dos rótulos que chocan van a distinta altura y ninguno se sale", () => {
    const [a, b, c] = escalonar(
      [
        { corto: "Telefónica", baja_media: -2 },
        { corto: "Indra", baja_media: 1 },
        { corto: "Vodafone", baja_media: 40 },
      ],
      40,
      600,
    );
    expect([a.nivel, b.nivel, c.nivel]).toEqual([0, 1, 0]);
    expect(a.izquierda).toBe(0);
    // Una baja negativa se queda en el cero de la línea.
    expect(a.x).toBe(0);
    expect(c.x).toBe(600);
    expect(c.izquierda).toBeLessThan(600);
  });
});

describe("tituloSegmentos", () => {
  const sitio = (valor: string, count: number, hhi: number, cuota: number): Segmento => ({
    dimension: "ccaa",
    valor,
    nombre: valor,
    count,
    hhi,
    importe: 1,
    comparables: 0,
    baja_media: null,
    lideres: [{ empresa: "TELEFONICA, S.A.", cuota, importe: 1 } as Segmento["lideres"][number]],
  });
  const titulo = (...segmentos: Segmento[]) => plano(tituloSegmentos(segmentos, () => "Telefónica"));

  it("dice dónde manda una y dónde no manda nadie", () => {
    expect(titulo(sitio("Comunidad Valenciana", 20, 5000, 70), sitio("Cataluña", 30, 900, 12))).toBe(
      "Telefónica domina la Comunidad Valenciana. En Cataluña no domina nadie.",
    );
  });

  it("no llama dominio a ganar casi todo de muy pocos contratos", () => {
    expect(titulo(sitio("La Rioja", 2, 9000, 95))).toBe("Quién domina en cada sitio");
  });

  it("donde nadie publica importes no dice que no domine nadie", () => {
    expect(titulo({ ...sitio("Cataluña", 30, 0, 0), importe: 0, lideres: [] })).toBe("Quién domina en cada sitio");
  });
});
