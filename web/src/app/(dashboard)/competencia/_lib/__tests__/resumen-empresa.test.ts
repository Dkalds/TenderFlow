import { describe, expect, it } from "vitest";

import type { Schemas } from "@/lib/api-types";

import { ACME, BETA, GAMMA, mercado, vencimiento } from "../../__tests__/competidores-fixtures";
import { TOPE_VENCIMIENTOS } from "../../_hooks/use-vencimientos";
import {
  bajaDe,
  dondeGana,
  duelo,
  fraseClave,
  fraseContraTi,
  fraseVencimientos,
  frenteALaMedia,
  hrefAnalisis,
  hrefCompetidores,
  ordenDeTecnologias,
} from "../resumen-empresa";

const plano = (texto: string) => texto.replace(/\u00a0/g, " ");

describe("hrefAnalisis", () => {
  it("lleva todas las identidades del grupo, las tecnologías y el periodo que se miran", () => {
    expect(hrefAnalisis({ ...ACME, empresa_ids: [1, 8] }, { enfoque: "SAP", periodo: "12m" })).toBe(
      "/competencia/empresa/1?ids=1%2C8&enfoque=SAP&periodo=12m",
    );
    expect(hrefAnalisis(BETA)).toBe("/competencia/empresa/2");
  });

  it("sin identidad en el maestro no hay análisis", () => {
    expect(hrefAnalisis(GAMMA)).toBeNull();
  });
});

describe("fraseClave", () => {
  const organo = (nombre: string) => nombre;

  it("avisa de que un contrato pesa casi la mitad", () => {
    const mayor = {
      empresa: "x",
      fecha: "2026-05-01",
      importe: 27.3e6,
      licitacion_id: "1",
      organo: "Hacienda",
      titulo: "x",
    };
    const e = { ...ACME, importe: 58.3e6, count: 17, mayor, anterior: { count: 18, importe: 1 } };
    expect(fraseClave(e, "en 2025", organo)).toMatch(/^Un solo contrato pesa el 47%: Hacienda, 27,3/);
  });

  it("compara con el año anterior si lo hay", () => {
    const e = (count: number, previo: number) => ({ ...ACME, count, anterior: { count: previo, importe: 1 } });
    expect(fraseClave(e(18, 3), "en 2025", organo)).toBe("Gana bastante más que en 2025.");
    expect(fraseClave(e(9, 31), "un año antes", organo)).toBe("Gana menos que un año antes.");
    expect(fraseClave(e(9, 8), "en 2025", organo)).toBe("Gana casi lo mismo que en 2025.");
    expect(fraseClave(e(9, 0), "en 2025", organo)).toBe("No ganó nada en 2025.");
    expect(fraseClave({ ...ACME, count: 9, anterior: null }, null, organo)).toBe("Ha ganado 9 contratos.");
    expect(fraseClave(e(1, 9), "en 2025", organo)).toBe("Ha ganado un único contrato.");
  });
});

it("la baja de pocos contratos no se da", () => {
  expect([ACME, BETA, GAMMA].map(bajaDe)).toEqual([20, null, null]);
});

it("compara una baja con la media, y a menos de un punto es como la media", () => {
  expect(frenteALaMedia(20, 15)).toBe("más que la media, 15,0%");
  expect(frenteALaMedia(8, 15)).toBe("menos que la media, 15,0%");
  expect(frenteALaMedia(15.5, 15)).toBe("como la media");
  expect(frenteALaMedia(15, null)).toBeNull();
});

it("dice dónde gana más y cuántas comunidades hay además", () => {
  const celda = (ccaa: string, importe: number, empresa = "Acme") => ({ empresa, ccaa, importe, count: 1 });
  const madrid = celda("Madrid", 5);
  const galicia = celda("Galicia", 9);
  expect(dondeGana("Acme", [])).toBeNull();
  expect(dondeGana("Acme", [madrid])).toEqual({ valor: "Madrid", nota: "" });
  expect(dondeGana("Acme", [madrid, galicia, celda("Aragón", 99, "Otra")])).toEqual({
    valor: "Galicia",
    nota: "y Madrid",
  });
  expect(dondeGana("Acme", [madrid, galicia, celda("Aragón", 1)])).toEqual({ valor: "Galicia", nota: "y 2 más" });
});

it("hrefCompetidores devuelve a lo que se miraba, si allí se ofrece", () => {
  const año = String(new Date().getFullYear());
  expect(hrefCompetidores({ enfoque: ["SAP"], clave: año })).toBe(
    `/competencia?vista=competidores&enfoque=SAP&periodo=${año}`,
  );
  // Con varias tecnologías se miraba «Lo que vendes»; doce meses es como abre.
  expect(hrefCompetidores({ enfoque: ["SAP", "MICROSOFT"], clave: "12m" })).toBe("/competencia?vista=competidores");
  expect(hrefCompetidores({ enfoque: [], clave: "todo" })).toBe("/competencia?vista=competidores");
});

describe("fraseVencimientos", () => {
  const organo = (nombre: string) => nombre;
  const uno = vencimiento({ licitacion_id: "L1", fecha_fin_efectiva: "2030-02-28" });

  it("cuenta cuántos y nombra el mayor, que es el primero que llega", () => {
    expect(fraseVencimientos([], organo)).toBe("Ningún contrato en los próximos 12 meses.");
    expect(fraseVencimientos([uno], organo)).toBe("1 contrato: Aena, el 28 feb 2030 (fecha estimada).");
    expect(fraseVencimientos([{ ...uno, fecha_fin_origen: "real" }, uno], organo)).toBe(
      "2 contratos; el mayor, Aena, el 28 feb 2030.",
    );
  });

  it("con el tope lleno puede haber más, y sin organismo ni fecha solo cuenta", () => {
    const lleno = Array.from({ length: TOPE_VENCIMIENTOS }, () => uno);
    expect(fraseVencimientos(lleno, organo)).toMatch(/^Al menos 50 contratos; el mayor, Aena/);
    expect(fraseVencimientos([{ ...uno, organo_contratacion: null, fecha_fin_efectiva: null }], organo)).toBe(
      "1 contrato.",
    );
  });

  it("los acuerdos marco se cuentan aparte: no son suyos", () => {
    const marco = { ...uno, sistema_contratacion: "marco" as const, organo_contratacion: "Hacienda" };
    expect(fraseVencimientos([marco, uno], organo)).toBe(
      "1 contrato: Aena, el 28 feb 2030 (fecha estimada). Está en 1 acuerdo marco que se acaba.",
    );
    // Una fila por lote: dos del mismo son un acuerdo marco.
    expect(fraseVencimientos([marco, marco, { ...marco, licitacion_id: "L2" }], organo)).toBe(
      "Ningún contrato en los próximos 12 meses. Está en 2 acuerdos marco que se acaban.",
    );
  });

  it("si los acuerdos marco llenan el tope, no dice que no haya contratos", () => {
    const marcos = (cuantos: number) =>
      Array.from({ length: cuantos }, (_, i) => ({
        ...uno,
        licitacion_id: `M${i}`,
        sistema_contratacion: "marco" as const,
      }));
    expect(fraseVencimientos(marcos(TOPE_VENCIMIENTOS), organo)).toBe(
      "Está en al menos 50 acuerdos marco que se acaban.",
    );
    expect(fraseVencimientos([...marcos(TOPE_VENCIMIENTOS - 1), uno], organo)).toBe(
      "Al menos 1 contrato; el mayor, Aena, el 28 feb 2030 (fecha estimada). Está en al menos 49 acuerdos marco que se acaban.",
    );
  });
});

it("fraseContraTi cuenta cómo acabó cada concurso en común", () => {
  const con = (...resultados: Schemas["Batalla"]["resultado"][]) =>
    fraseContraTi({
      empresa_key: "1",
      ventana: "últimos 24 meses",
      sin_nif_propio: false,
      contradicciones: 0,
      claves: ["1"],
      n: resultados.length,
      batallas: resultados.map(
        (resultado, i) => ({ licitacion_id: `L${i}`, titulo: "x", resultado }) as Schemas["Batalla"],
      ),
    });
  expect(con()).toBe("No has coincidido con ella en ningún concurso en dos años.");
  expect(con("sin_resolver")).toBe("1 concurso juntos en dos años: sin resolver.");
  expect(con("ellos_ganaron", "ellos_ganaron", "ganamos", "sin_resolver")).toBe(
    "4 concursos juntos en dos años: ganaste 1, ganaron ellos 2.",
  );
});

describe("duelo", () => {
  const fila = (rotulo: string, filas = duelo(ACME, BETA, null)) => filas.find((f) => f.rotulo === rotulo);

  it("marca quién va por delante, y nadie en un empate", () => {
    expect(fila("Cuota")).toEqual({ rotulo: "Cuota", a: "40,0%", b: "16,0%", mas: "a" });
    expect(plano(fila("Adjudicado")!.a)).toBe("1 M €");
    expect(fila("Contratos", duelo(ACME, { ...BETA, count: 10 }, null))?.mas).toBeNull();
  });

  it("un 0 medido es un dato; una medida ausente se dice y no gana a nadie", () => {
    expect(fila("Gana sin rival")).toMatchObject({ a: "10,0%", b: "0,0%", mas: "a" });
    expect(fila("Baja media")).toMatchObject({ a: "20,0%", b: "sin dato", mas: null });
    expect(fila("Mayor contrato")).toMatchObject({ a: "sin dato", b: "sin dato", mas: null });
  });

  it("sin importes publicados no dice 0 € ni 0%", () => {
    const filas = duelo({ ...ACME, importe: 0, cuota: 0 }, BETA, null);
    expect(fila("Adjudicado", filas)).toMatchObject({ a: "sin dato", mas: null });
    expect(fila("Cuota", filas)).toMatchObject({ a: "sin dato", mas: null });
  });

  it("solo compara con antes si las dos tienen un antes", () => {
    const conAntes = { ...ACME, anterior: { count: 3, importe: 1 } };
    expect(fila("Contratos en 2025", duelo(conAntes, BETA, "en 2025"))).toBeUndefined();
    const otra = { ...BETA, anterior: { count: 7, importe: 1 } };
    expect(fila("Contratos en 2025", duelo(conAntes, otra, "en 2025"))).toMatchObject({ a: "3", b: "7", mas: "b" });
  });
});

it("el orden de las tecnologías es el del mercado, el mismo para todas las empresas", () => {
  const segmento = (dimension: "ccaa" | "tecnologia", valor: string) =>
    ({ dimension, valor }) as Schemas["SegmentoCompetencia"];
  const segmentos = [segmento("ccaa", "Madrid"), segmento("tecnologia", "SAP"), segmento("tecnologia", "MICROSOFT")];
  expect(ordenDeTecnologias(mercado({ segmentos }))).toEqual(["SAP", "MICROSOFT"]);
  expect(ordenDeTecnologias(undefined)).toEqual([]);
});
