/** La ficha en palabras: lo que se enseña y lo que se puede quitar. */

import { describe, expect, it } from "vitest";
import { textoAviso, textoSinCubrir } from "../_lib/avisos";
import { chipsDeFicha, compactar, contratosDetras, leerFicha, quitarDeFicha } from "../_lib/ficha";
import { respuesta } from "./datos";

const SIN_ETIQUETA = (codigo: string) => codigo;
const textos = (ficha: Parameters<typeof chipsDeFicha>[0]) =>
  chipsDeFicha(ficha, SIN_ETIQUETA).map((c) => c.texto.replace(/\u00a0/g, " "));

describe("chipsDeFicha", () => {
  it("dice cada filtro de la pregunta del propietario", () => {
    expect(textos({ tecnologias: ["SAP"], ministerio: "Ministerio de Defensa", baja_min: 20 })).toEqual([
      "SAP",
      "Ministerio de Defensa y sus organismos",
      "Baja: desde 20%",
    ]);
  });

  it("junta las alternativas y los dos límites de una cantidad", () => {
    expect(
      textos({
        tecnologias: ["SAP", "ORACLE"],
        ccaa: ["Andalucía"],
        provincia: ["Toledo"],
        presupuesto_min: 100000,
        presupuesto_max: 500000,
        ofertas_min: 1,
        ofertas_max: 1,
        organos_excluir: ["INTA"],
      }),
    ).toEqual([
      "SAP o Oracle",
      "Excepto: INTA",
      "Andalucía o Toledo",
      "Presupuesto: entre 100.000 € y 500.000 €",
      "Ofertas recibidas: 1",
    ]);
  });

  it("la duración va en años si son justos, y el CPV con sus ocho cifras", () => {
    expect(textos({ cpv: ["72", "72212"], duracion_min: 37 })).toEqual([
      "CPV: 72000000 o 72212000",
      "Duración: desde 37 meses",
    ]);
    expect(textos({ duracion_min: 24, duracion_max: 48 })).toEqual(["Duración: entre 2 años y 4 años"]);
    expect(textos({ duracion_max: 12 })).toEqual(["Duración: hasta 1 año"]);
  });

  it("quién ganó y si quedó desierto, en palabras", () => {
    expect(textos({ adjudicataria: "pyme" })).toEqual(["Ganados por pymes"]);
    expect(textos({ adjudicataria: "ute", situacion: "desierta" })).toEqual(["Ganados por una UTE", "Desiertos"]);
  });

  it("un límite de cero es un filtro; un campo vacío, no", () => {
    expect(textos({ baja_max: 0, ofertas_max: 0, baja_min: null, texto: [] })).toEqual([
      "Baja: hasta 0%",
      "Ofertas recibidas: hasta 0",
    ]);
  });

  it("ningún filtro se aplica sin decirlo", () => {
    const ficha = {
      tecnologias: ["SAP"],
      texto: ["nóminas"],
      cpv: ["72"],
      ministerio: "Ministerio de Defensa",
      sector: "sanidad",
      organos: ["INTA"],
      organos_excluir: ["ISDEFE"],
      empresas: ["Indra"],
      adjudicataria: "ute",
      ccaa: ["Madrid"],
      provincia: ["Toledo"],
      procedimiento: ["1"],
      situacion: "adjudicada",
      presupuesto_min: 1,
      presupuesto_max: 2,
      adjudicado_min: 1,
      adjudicado_max: 2,
      baja_min: 1,
      baja_max: 2,
      tarifa_min: 1,
      tarifa_max: 2,
      perfiles: ["consultor"],
      ofertas_min: 1,
      ofertas_max: 2,
      peso_precio_min: 1,
      peso_precio_max: 2,
      duracion_min: 1,
      duracion_max: 2,
      publicada_desde: "2026-01-01",
      publicada_hasta: "2026-02-01",
      adjudicada_desde: "2026-01-01",
      adjudicada_hasta: "2026-02-01",
      cierra_desde: "2026-01-01",
      cierra_hasta: "2026-02-01",
      vence_desde: "2026-01-01",
      vence_hasta: "2026-02-01",
    } as const satisfies Parameters<typeof chipsDeFicha>[0];
    const quitables = chipsDeFicha(ficha, SIN_ETIQUETA).flatMap((c) => c.campos);
    expect([...quitables].sort()).toEqual(Object.keys(ficha).sort());
  });
});

describe("quitarDeFicha", () => {
  it("quita el filtro entero y deja lo demás", () => {
    const ficha = { tecnologias: ["SAP" as const], baja_min: 10, baja_max: 20, salida: "listado" as const };
    const [, baja] = chipsDeFicha(ficha, SIN_ETIQUETA);
    expect(quitarDeFicha(ficha, baja)).toEqual({ tecnologias: ["SAP"] });
  });
});

describe("compactar y leerFicha", () => {
  it("la dirección solo lleva lo que se pidió", () => {
    expect(
      compactar({ tecnologias: ["SAP"], texto: [], sector: null, por_anio: false, orden: "recientes", baja_min: 0 }),
    ).toEqual({ tecnologias: ["SAP"], baja_min: 0 });
  });

  it("una dirección tocada a mano no rompe la pantalla", () => {
    expect(leerFicha("x")).toBeNull();
    expect(leerFicha([1])).toBeNull();
    expect(leerFicha(null)).toBeNull();
    expect(leerFicha({ tecnologias: "SAP", baja_min: 20, inventado: 1, sector: 3 })).toEqual({ baja_min: 20 });
    expect(textos(leerFicha({ situacion: "constructor", sector: "toString" })!)).toEqual([
      "Sector: toString",
      "constructor",
    ]);
  });
});

describe("contratosDetras", () => {
  it("de una empresa del ranking a sus contratos", () => {
    expect(
      contratosDetras({ salida: "ranking_empresas", medida: "importe", tecnologias: ["SAP"] }, { empresa: "ACME SL" }),
    ).toEqual({ tecnologias: ["SAP"], empresas: ["ACME SL"] });
  });

  it("un nombre más largo de lo que admite la ficha se corta entre palabras", () => {
    const [nombre] = contratosDetras({}, { organo: `${"Dirección General ".repeat(8)}` }).organos ?? [];
    expect(nombre.length).toBeLessThanOrEqual(120);
    expect(nombre).toMatch(/(Dirección|General)$/);
  });

  it("el año de una cifra acota la fecha con la que se contó, sin ampliar la pedida", () => {
    expect(
      contratosDetras({ salida: "suma_adjudicado", por_anio: true, adjudicada_desde: "2024-06-01" }, { anio: 2024 }),
    ).toEqual({ adjudicada_desde: "2024-06-01", adjudicada_hasta: "2024-12-31", adjudicado_min: 0.01 });
    expect(contratosDetras({ salida: "recuento", por_anio: true }, { anio: 2025 })).toEqual({
      publicada_desde: "2025-01-01",
      publicada_hasta: "2025-12-31",
    });
  });

  it("de una baja media o de lo adjudicado, solo los contratos que entraron en la cuenta", () => {
    const baja = contratosDetras({ salida: "baja_media", tecnologias: ["SAP"] });
    expect(baja).toEqual({ tecnologias: ["SAP"], baja_min: -100 });
    expect(textos(baja)).toEqual(["SAP", "Con baja calculada"]);
    const adjudicado = contratosDetras({ salida: "suma_adjudicado" });
    expect(adjudicado).toEqual({ adjudicado_min: 0.01 });
    expect(textos(adjudicado)).toEqual(["Con importe adjudicado"]);
    expect(contratosDetras({ salida: "media_adjudicado" })).toEqual(adjudicado);
    expect(contratosDetras({ salida: "media_ofertas", por_anio: true }, { anio: 2026 })).toEqual({
      ofertas_min: 1,
      adjudicada_desde: "2026-01-01",
      adjudicada_hasta: "2026-12-31",
    });
  });

  it("los límites pedidos no se tocan", () => {
    expect(contratosDetras({ salida: "baja_media", baja_max: 10 })).toEqual({ baja_max: 10 });
    expect(contratosDetras({ salida: "suma_adjudicado", adjudicado_min: 5000 })).toEqual({ adjudicado_min: 5000 });
  });
});

describe("textoSinCubrir", () => {
  it("dice todo lo que no se ha mirado en una frase, y nada si no falta nada", () => {
    expect(textoSinCubrir(respuesta(), {})).toBeNull();
    expect(textoSinCubrir(respuesta({ sin_cubrir: ["pymes"] }), {})).toBe("No se ha tenido en cuenta si son pymes.");
    expect(textoSinCubrir(respuesta({ sin_cubrir: ["ute", "lotes", "cuota"] }), {})).toBe(
      "No se ha tenido en cuenta si la ganadora es una UTE, cómo se divide en lotes ni la cuota de mercado.",
    );
  });

  it("si los requisitos se buscan como palabras, dice dónde", () => {
    const pide = respuesta({ sin_cubrir: ["requisitos"] });
    expect(textoSinCubrir(pide, {})).not.toMatch(/título/);
    expect(textoSinCubrir(pide, { texto: ["ISO 27001"] })).toMatch(/en el título y la descripción, no en los pliegos/);
  });
});

describe("textoAviso", () => {
  it("la cobertura de las tarifas va con sus dos números", () => {
    expect(textoAviso({ tipo: "pliegos_leidos", n: 84, de: 1560 }, "listado")).toBe(
      "Hemos leído 1560 pliegos; 84 traen precio por hora.",
    );
  });

  it("un organismo sin clasificar puede tener ministerio y no sector: no se dice qué le falta", () => {
    expect(textoAviso({ tipo: "organismos_sin_clasificar", n: 2 }, "listado")).toBe(
      "2 contratos cumplen lo demás, pero su organismo está sin clasificar.",
    );
  });

  it("lo que no consta no se cuenta como un no", () => {
    expect(textoAviso({ tipo: "pyme_desconocida", n: 1 }, "listado")).toBe(
      "1 contrato cumple lo demás, pero no publica si lo ganó una pyme.",
    );
    expect(textoAviso({ tipo: "desierta_desconocida", n: 2 }, "listado")).toBe(
      "2 contratos cumplen lo demás, pero no consta si quedaron desiertos.",
    );
    expect(textoAviso({ tipo: "desierta_en_parte", n: 2 }, "recuento")).toBe(
      "No se cuentan 2 contratos con algún lote desierto y otro adjudicado o sin resolver.",
    );
  });

  it("un repetido se esconde de la lista y cuenta en la cifra", () => {
    expect(textoAviso({ tipo: "posibles_repetidos", n: 1 }, "listado")).toMatch(/^No se enseña 1 contrato/);
    expect(textoAviso({ tipo: "posibles_repetidos", n: 3 }, "recuento")).toMatch(/^3 contratos .* dos veces/);
  });
});
