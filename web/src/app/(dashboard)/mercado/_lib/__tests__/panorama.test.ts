import { describe, expect, it } from "vitest";

import { ambito, comunidad, IBM, MERCADO, SAP, TODA } from "../../__tests__/datos";
import { competencia, dondeSeCompra, presupuesto, prisa, quienCompra, rotuloTramo, titularPanorama } from "../panorama";

const llano = <T>(dicho: T): T => JSON.parse(JSON.stringify(dicho).replace(/\u00a0/g, " ")) as T;

describe("titularPanorama", () => {
  it("dice cuántas, el cambio, cómo fue cada mitad del año y cuánto pesa en el total", () => {
    expect(llano(titularPanorama(SAP, TODA, MERCADO.meses))).toEqual({
      primera: "137 licitaciones de SAP en un año.",
      segunda: "Un 29 % menos que el anterior.",
      detalle:
        "De enero a junio, un 29 % menos. De julio a diciembre, un 29 % menos. Son 2 de cada 100 licitaciones de tecnología.",
    });
  });

  it("con muy pocas no busca tendencias, y cuenta las que quedan fuera del total", () => {
    expect(titularPanorama(IBM, TODA, MERCADO.meses).detalle).toBe(
      "Otra llegó por una plataforma que aún no tiene el año anterior completo.",
    );
    expect(titularPanorama({ ...IBM, recientes_fuera: 0 }, TODA, MERCADO.meses).detalle).toBe(
      "Muy pocas para buscar una tendencia.",
    );
  });

  it.each([0, 1])("con más en plazo que contadas (%i fuera), dice qué cuenta el año", (recientes_fuera) => {
    const ahora = { ...IBM, recientes_fuera, actual: 0, en_plazo: 52 };
    expect(titularPanorama(ahora, TODA, MERCADO.meses).detalle).toBe(
      "El año llega hasta diciembre y solo cuenta las plataformas con los dos años completos.",
    );
  });
});

describe("prisa", () => {
  it.each([
    [0, 0, "Ahora mismo no hay ninguna en plazo."],
    [1, 0, "No cierra antes del 16 de enero."],
    [5, 0, "Ninguna cierra antes del 16 de enero."],
    [5, 1, "Una cierra antes del 16 de enero."],
    [5, 5, "Todas cierran antes del 16 de enero."],
    [264, 126, "126 cierran antes del 16 de enero."],
  ])("con %i en plazo y %i que cierran pronto: «%s»", (en_plazo, cierran_pronto, frase) => {
    expect(prisa({ ...SAP, en_plazo, cierran_pronto }, "2027-01-16")).toBe(frase);
  });
});

describe("presupuesto", () => {
  it("da el típico, entre qué dos está la mitad y si es mayor que en el conjunto", () => {
    expect(llano(presupuesto(SAP, TODA))).toMatchObject({
      titulo: "El presupuesto típico es de 132.000 €",
      nota: "Sin IVA. La mitad está entre 55.444 € y 439.661 €. Más que en el conjunto de la tecnología, 68.005 €.",
      total: expect.stringMatching(/^En total, 13,6 M €\. Las 8 de más de 5 millones son el 6 %\.$/),
    });
    expect(presupuesto({ ...SAP, presupuesto_tipico: null, sin_importe: 129 }, TODA)).toMatchObject({
      titulo: "Muy pocas dicen su presupuesto",
      nota: "Con presupuesto sin IVA, 8 de 137. Hacen falta 20 para dar uno típico.",
    });
  });

  it("rotula cada tramo entero y en breve", () => {
    const rotulos = SAP.tramos.map((t) => llano([rotuloTramo(t), rotuloTramo(t, true)]));
    expect(rotulos).toEqual([
      ["Menos de 15.000 €", "hasta 15 mil"],
      ["15.000 a 60.000", "15 a 60 mil"],
      ["60.000 a 140.000", "60 a 140 mil"],
      ["140.000 a 500.000", "140 a 500 mil"],
      ["500.000 a 1 M €", "0,5 a 1 M"],
      ["1 a 5 M €", "1 a 5 M"],
      ["Más de 5 M €", "más de 5 M"],
    ]);
  });
});

describe("competencia", () => {
  it("compara con toda la tecnología, y en el total dice qué pasa con una sola oferta", () => {
    expect(llano(competencia(SAP, TODA))).toEqual({
      titulo: "El 45 % de los contratos recibe una sola oferta",
      nota: "De 282 adjudicados en los dos últimos años. En toda la tecnología, el 53 %.",
    });
    expect(competencia(TODA, TODA).nota).toContain("Con una sola, lo normal es que el precio no baje.");
    expect(competencia({ ...IBM, contratos: 0 }, TODA)).toEqual({
      titulo: "Todavía no hay contratos suficientes para medir la competencia",
      nota: "Ninguno adjudicado en los dos últimos años.",
    });
  });
});

describe("quién compra y dónde", () => {
  it("dice qué es la central de compras, que si no parecería un órgano más", () => {
    expect(quienCompra(TODA)).toEqual({
      titulo: "La Junta de Contratación Centralizada publica una de cada nueve",
      nota: "Compra para organismos de todo el Estado. Las demás se reparten entre 1.830 órganos.",
    });
    expect(quienCompra(SAP)).toEqual({
      titulo: "73 órganos compran SAP",
      nota: "El que más, Mutua Universal Mugenat, con 19 de 137.",
    });
  });

  it("deja fuera a las comunidades que solo enseñan una parte de lo suyo", () => {
    expect(llano(dondeSeCompra(TODA))).toMatchObject({
      titulo: "Madrid y Cataluña publican la mitad",
      filas: [{ ccaa: "Madrid" }, { ccaa: "Cataluña" }],
    });
    expect(llano(dondeSeCompra(SAP)).titulo).toBe("Cataluña y Madrid publican el 58 %");
    expect(llano(dondeSeCompra(ambito("X", 9, 30, { comunidades: [comunidad("Ceuta", 30)] }))).titulo).toBe(
      "Ceuta publica el 100 %",
    );
    expect(dondeSeCompra(IBM).titulo).toBe("Ninguna dice su comunidad");
  });
});
