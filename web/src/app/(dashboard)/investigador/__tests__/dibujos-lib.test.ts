/** Las burbujas de lo que vence y de lo que suma, los meses, los nombres cortos y las páginas de los pliegos. */
import { describe, expect, it } from "vitest";
import { llenarVasos, ponerColumnas, ponerEnFila, posar, posarCabiendo, type Burbuja } from "../_lib/burbujas";
import {
  enQueFechas,
  enVentana,
  hastaCuando,
  masMeses,
  mesesDe,
  nombreMes,
  posicionDia,
  soloEseMes,
  tocaVentana,
  ultimoDia,
} from "../_lib/meses";
import { ponerMural, ponerTira, rectangulos } from "../_lib/mural";
import { cortar, enBurbuja, nombreCortoEmpresa } from "../_lib/nombres";
import { paginasPliego } from "./datos";

/** Dos burbujas se tocan como mucho: nunca se tapan. */
function seTapan(burbujas: readonly Burbuja<unknown>[]): boolean {
  return burbujas.some((a, i) =>
    burbujas.slice(i + 1).some((b) => Math.hypot(a.x - b.x, a.y - b.y) < a.r + b.r - 1e-6),
  );
}

describe("las burbujas", () => {
  const CAIDA = { desvio: 30, salto: 3, coste: 0.5 };

  it("caen sin taparse ni cruzar su pared", () => {
    const puestas = posar(
      [20, 14, 9, 9, 6, 3].map((r, i) => ({ dato: i, r, x: 50, desde: 0, hasta: 100 })),
      CAIDA,
    );
    expect(seTapan(puestas)).toBe(false);
    for (const { x, y, r } of puestas) {
      expect(y).toBeGreaterThanOrEqual(r);
      expect(x - r).toBeGreaterThanOrEqual(0);
      expect(x + r).toBeLessThanOrEqual(100);
    }
  });

  it("encogen todas a la vez hasta que caben, y la mayor sigue siendo la mayor", () => {
    const puestas = posarCabiendo(
      Array.from({ length: 40 }, (_, i) => ({ dato: i, x: 50, desde: 0, hasta: 100, importe: (i + 1) * 1_000 })),
      { ...CAIDA, radioMaximo: 30, cabe: ({ y, r }) => y + r <= 120 },
    );
    expect(puestas).toHaveLength(40);
    expect(Math.max(...puestas.map(({ y, r }) => y + r))).toBeLessThanOrEqual(120);
    expect(puestas.reduce((a, b) => (b.r > a.r ? b : a)).dato).toBe(39);
  });

  it("dos años se comparan: el mismo importe ocupa lo mismo en los dos vasos", () => {
    const [uno, otro] = llenarVasos(
      [
        [{ dato: "a", importe: 400 }],
        [
          { dato: "b", importe: 400 },
          { dato: "c", importe: 100 },
        ],
      ],
      { ancho: 200, alto: 200 },
    );
    const radio = (vaso: Burbuja<string>[], dato: string) => vaso.find((b) => b.dato === dato)!.r;
    expect(radio(uno, "a")).toBeCloseTo(radio(otro, "b"));
    // El área es el importe: cuatro veces más, el doble de radio.
    expect(radio(otro, "b") / radio(otro, "c")).toBeCloseTo(2);
    expect(seTapan(otro)).toBe(false);
  });

  it("en fila caben a lo ancho y por debajo del titular", () => {
    const fila = ponerEnFila([900, 400, 100, 1], { ancho: 600, minimo: 80, techo: (x) => (x > 300 ? 100 : 250) });
    expect(fila.at(-1)!.cx).toBeLessThanOrEqual(600);
    for (const { cx, r } of fila) expect(2 * r).toBeLessThanOrEqual(cx - r > 300 ? 100 : 250);
  });

  it("en columnas hay un punto por contrato, y con muchos cada punto vale por varios", () => {
    const huecos = [80, 240].map((cx) => ({ cx, ancho: 100, alto: 200 }));
    const pocos = ponerColumnas([12, 3], huecos, 284);
    expect(pocos.cada).toBe(1);
    expect(pocos.columnas.map((c) => c.length)).toEqual([12, 3]);
    expect(Math.max(...pocos.columnas.flat().map((g) => g.y))).toBeLessThan(284);
    const muchos = ponerColumnas([12_000, 300], huecos, 284);
    expect(muchos.cada).toBeGreaterThan(1);
    expect(muchos.columnas[0]).toHaveLength(Math.ceil(12_000 / muchos.cada));
  });
});

describe("los meses", () => {
  const HOY = "2026-12-31";

  it("enseña todos los del tramo, también los vacíos", () => {
    const meses = mesesDe(
      [
        { mes: "2026-11", contratos: 2, importe: 100 },
        { mes: "2027-02", contratos: 5, importe: null },
      ],
      { vence_desde: HOY, vence_hasta: "2027-03-31" },
      HOY,
    );
    expect(meses.map((m) => [m.mes, m.contratos])).toEqual([
      ["2026-11", 2],
      ["2026-12", 0],
      ["2027-01", 0],
      ["2027-02", 5],
      ["2027-03", 0],
    ]);
  });

  it("una ventana de diez años no estira el eje más allá de lo que mira la API", () => {
    const meses = mesesDe([{ mes: "2026-10", contratos: 1, importe: 1 }], { vence_hasta: "2037-01-01" }, HOY);
    expect(meses[0].mes).toBe("2026-10");
    expect(meses.at(-1)!.mes).toBe("2028-08");
  });

  it("dice las fechas como se dirían", () => {
    expect(enQueFechas({ vence_desde: HOY, vence_hasta: "2027-06-30" }, HOY)).toBe("de aquí a junio");
    expect(enQueFechas({ vence_desde: HOY, vence_hasta: "2027-07-01" }, HOY)).toBe("de aquí al 1 de julio");
    // Sin la primera fecha entran también los que ya vencieron.
    expect(enQueFechas({ vence_hasta: "2027-06-30" }, HOY)).toMatch(/^hasta el 30 jun/);
    expect(hastaCuando("2027-06-30", HOY)).toBe("Hasta junio");
    expect(hastaCuando("2027-07-01", HOY)).toBe("Hasta el 1 de julio");
    expect(nombreMes("2028-06", HOY)).toBe("junio de 2028");
    // Si no empieza hoy, las dos fechas.
    expect(enQueFechas({ vence_desde: "2027-02-01", vence_hasta: "2027-06-30" }, HOY)).toMatch(/2027/);
    expect(enQueFechas({}, HOY)).toBeNull();
  });

  it("sabe cuándo acaba un mes y dónde cae un día", () => {
    expect(ultimoDia("2028-02")).toBe("2028-02-29");
    expect(masMeses(HOY, 2)).toBe("2027-02");
    expect(posicionDia("2027-01-01", "2026-12")).toBeCloseTo(1, 1);
    expect(soloEseMes({ tecnologias: ["SAP"] }, "2027-04")).toEqual({
      tecnologias: ["SAP"],
      vence_desde: "2027-04-01",
      vence_hasta: "2027-04-30",
    });
    expect(enVentana("2027-04-30", { vence_hasta: "2027-04-30" })).toBe(true);
    expect(enVentana("2027-04-30", { vence_desde: "2027-05-01" })).toBe(false);
    // Un mes entra aunque solo sea por un día.
    expect(tocaVentana("2027-04", { vence_desde: "2027-04-30" })).toBe(true);
    expect(tocaVentana("2027-04", { vence_hasta: "2027-04-01" })).toBe(true);
    expect(tocaVentana("2027-04", { vence_desde: "2027-05-01" })).toBe(false);
  });
});

describe("los nombres cortos", () => {
  it("una empresa pierde la forma jurídica, o se queda en sus siglas", () => {
    expect(nombreCortoEmpresa("SISTEMAS INTEGRALES DE REDES, S.L. (SIRT)")).toBe("SIRT");
    expect(nombreCortoEmpresa("Informática El Corte Inglés, S.A.")).toBe("Informática El Corte Inglés");
    expect(nombreCortoEmpresa("ACME SL")).toBe("ACME");
    expect(nombreCortoEmpresa("ACME TECNOLOGÍA S.A.U. (Sociedad Unipersonal)")).toBe("ACME TECNOLOGÍA");
  });

  it("se corta entre palabras, y se ve que se cortó", () => {
    expect(cortar("Servicios Avanzados de Consultoría", 20)).toBe("Servicios Avanzados…");
    expect(cortar("Corto", 20)).toBe("Corto");
    expect(cortar("Otorrinolaringología", 6)).toBe("Otorri…");
  });

  it("dentro de una burbuja va entero o no va", () => {
    expect(enBurbuja("Ayuntamiento de Madrid", 15)).toEqual(["Ayuntamiento de", "Madrid"]);
    expect(enBurbuja("Ayuntamiento de Madrid", 8)).toEqual([]);
    expect(enBurbuja("Uno Dos Tres", 4)).toEqual([]);
  });
});

describe("el mural de páginas", () => {
  const pliegos = [
    paginasPliego({ licitacion_id: "A", documento_id: 1, paginas: 40, con_todo: [3], con_parte: [4, 5] }),
    paginasPliego({ licitacion_id: "A", documento_id: 2, paginas: 12, con_todo: [1] }),
    paginasPliego({ licitacion_id: "B", documento_id: 3, paginas: 90 }),
  ];

  it("una celda por página, sin salirse, con los documentos de un expediente juntos", () => {
    const { celda, expedientes } = ponerMural(pliegos, { ancho: 1292, alto: 200 });
    expect(expedientes.map(({ id, paginas, conTodo }) => [id, paginas, conTodo])).toEqual([
      ["A", 52, 2],
      ["B", 90, 0],
    ]);
    const celdas = expedientes.flatMap((e) => e.celdas);
    expect(celdas).toHaveLength(142);
    expect(Math.max(...celdas.map((c) => c.x + celda.w / 2))).toBeLessThanOrEqual(1292);
    expect(Math.max(...celdas.map((c) => c.y + celda.h / 2))).toBeLessThanOrEqual(200.01);
    expect(celdas.filter((c) => c.tono === "todo").map((c) => [c.documento, c.pagina])).toEqual([
      [1, 3],
      [2, 1],
    ]);
    expect(expedientes[1].x).toBeGreaterThanOrEqual(expedientes[0].x + expedientes[0].ancho);
  });

  it("un pliego suelto va en filas, y cada tono en su trazo", () => {
    const tira = ponerTira(pliegos[0], 26);
    expect(tira).toHaveLength(40);
    expect(tira[26]).toMatchObject({ x: 0.5, y: 1.5 });
    expect(rectangulos(tira, "parte", 0.8, 1).match(/M/g)).toHaveLength(2);
    expect(rectangulos(ponerTira(pliegos[2], 26), "todo", 0.8, 1)).toBe("");
  });
});
