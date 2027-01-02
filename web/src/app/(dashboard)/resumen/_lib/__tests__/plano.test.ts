/** Lo que se escribe sobre la costa, y qué se calla cuando no cabe. */
import { describe, expect, it } from "vitest";
import { diaCercano } from "../carta";
import { planificar, type Medidas, type Tramo } from "../plano";
import { cierre, HOY } from "./cierre";

const PORTATIL: Medidas = { ancho: 1348, alto: 640, ancha: true, ocupado: [] };
const TELEFONO: Medidas = { ancho: 390, alto: 893, ancha: false, ocupado: [] };
const TODO = [{ x0: 0, y0: 0, x1: 2000, y1: 2000 }];

const planear = (cambios: Partial<Parameters<typeof planificar>[0]> = {}) =>
  planificar({
    medidas: PORTATIL,
    hoy: HOY,
    marcas: [cierre()],
    dias: [{ dia: 8, fecha: "2027-01-08", count: 12 }],
    tramo: null,
    conImporte: true,
    ...cambios,
  });

describe("el nombre de una licitación", () => {
  it("abrevia «Ayuntamiento» solo en el dibujo", () => {
    const [marca] = planear().marcas;
    expect(marca.nombre).toEqual(["Ayto. de Vigo"]);
    // La ficha y el nombre accesible leen el del cierre.
    expect(marca.cierre.corto).toBe("Ayuntamiento de Vigo");
  });

  it("solo abrevia al principio y la palabra entera", () => {
    const nombre = (corto: string) => planear({ marcas: [cierre({ corto })] }).marcas[0].nombre.join(" ");
    expect(nombre("Patronato del Ayuntamiento de Lugo")).toBe("Patronato del Ayuntamiento de Lugo");
    expect(nombre("Ayuntamientos Unidos")).toBe("Ayuntamientos Unidos");
  });

  it.each([
    ["con pocas licitaciones lleva el importe al pie", 1_200_000, true, "1,2 M €"],
    ["con todo el mercado, no", 1_200_000, false, undefined],
    ["y sin importe publicado no hay pie", null, true, undefined],
  ])("%s", (_caso, importe, conImporte, pie) => {
    const [marca] = planear({ marcas: [cierre({ importe })], conImporte }).marcas;
    expect(marca.pie?.replace(/\s/g, " ")).toBe(pie);
  });

  it("la que no tiene sitio no llega al dibujo", () => {
    expect(planear({ medidas: { ...PORTATIL, ocupado: TODO } }).marcas).toEqual([]);
  });

  it("los días que quedan se escriben hasta la que se pide", () => {
    expect(planear({ contar: "EXP-1" }).cuentaAtras).toMatchObject({ dias: 8 });
    expect(planear().cuentaAtras).toBeNull();
  });
});

describe("la que va sin nombre", () => {
  const sinNombre = (id: string) => cierre({ id, clase: "parati", sinNombre: true });

  it("va en la curva de su día, sin rótulo y sin el importe, y resta su punto", () => {
    const { marcas, puntos, curvas, ex, ey } = planear({ marcas: [sinNombre("A"), sinNombre("B")], conImporte: false });
    expect(marcas.map(({ cierre: { id }, nombre, pie, sitio }) => [id, nombre, pie, sitio.lado])).toEqual([
      ["A", [], undefined, null],
      ["B", [], undefined, null],
    ]);
    const enPantalla = new Map(curvas.map((xy, dia) => [dia, xy.map((c, i) => c * (i % 2 ? ey : ex))]));
    for (const { sitio } of marcas) expect(diaCercano(enPantalla, sitio.x, sitio.y, Infinity)).toBe(8);
    expect(puntos.get(8)!.length / 2).toBe(10);
  });

  it("deja elegir sitio antes a las que lo llevan y al rótulo de los días con más cierres", () => {
    const tramo: Tramo = { desde: "2027-01-04", hasta: "2027-01-08", count: 12, de: 4, a: 8 };
    const solas = planear({ tramo });
    const juntas = planear({ tramo, marcas: [...Array.from({ length: 6 }, (_, i) => sinNombre(`S${i}`)), cierre()] });
    expect(juntas.rotuloTramo).toEqual(solas.rotuloTramo);
    expect(juntas.marcas.find((m) => m.cierre.id === "EXP-1")).toEqual(solas.marcas[0]);
    expect(juntas.marcas).toHaveLength(7);
  });
});

it("la licitación con nombre resta un punto a su día; el rótulo de los días con más cierres, no", () => {
  const puntos = (cambios: Parameters<typeof planear>[0]) => planear(cambios).puntos.get(8)!.length / 2;
  expect(puntos({ marcas: [] })).toBe(12);
  const tramo: Tramo = { desde: "2027-01-04", hasta: "2027-01-08", count: 12, de: 4, a: 8 };
  expect(puntos({ tramo })).toBe(11);
});

describe("el rótulo de hoy", () => {
  const rotulo = (medidas: Medidas) => planear({ medidas }).rotuloHoy;

  it("dice el día, con el mes entero si el mapa es ancho", () => {
    expect(rotulo(PORTATIL)?.texto).toBe("Hoy, 31 de diciembre");
    expect(rotulo(TELEFONO)?.texto).toBe("Hoy, 31 dic");
  });

  it("si algo le pisa el sitio por poco se corre hacia donde sube la orilla", () => {
    const libre = rotulo(PORTATIL)!;
    // Un botón que llega a sus primeros diez píxeles.
    const borde = libre.x - libre.texto.length * 3.8 + 10;
    const corrido = rotulo({ ...PORTATIL, ocupado: [{ x0: 20, y0: 280, x1: borde, y1: 330 }] })!;
    expect(corrido).toMatchObject({ texto: libre.texto, giro: libre.giro, x: libre.x + 16 });
    expect(corrido.y).toBeLessThan(libre.y);
  });

  it("y si ni así cabe, se calla", () => {
    expect(rotulo({ ...PORTATIL, ocupado: [{ x0: 20, y0: 280, x1: 400, y1: 330 }] })).toBeNull();
  });
});

describe("los rótulos de los días", () => {
  it("dicen cuántos quedan y, si el mapa es ancho, qué día es", () => {
    const de = (medidas: Medidas) => planear({ medidas }).rotulosDia.map(({ dia, fecha }) => [dia, fecha]);
    expect(de(PORTATIL)).toEqual([
      [7, "7 ene"],
      [15, "15 ene"],
      [30, "30 ene"],
    ]);
    expect(de(TELEFONO)).toEqual([
      [7, null],
      [15, null],
      [30, null],
    ]);
  });

  it("se calla el que queda debajo de algo, y una marca no los pisa", () => {
    const { rotulosDia } = planear();
    const siete = rotulosDia[0];
    const encima = { x0: siete.x - 5, y0: siete.y - 5, x1: siete.x + 5, y1: siete.y + 5 };
    const tapado = planear({ medidas: { ...PORTATIL, ocupado: [encima] } });
    expect(tapado.rotulosDia.map(({ dia }) => dia)).toEqual([15, 30]);
  });
});

describe("los días con más cierres", () => {
  const tramo: Tramo = { desde: "2027-01-12", hasta: "2027-01-16", count: 227, de: 12, a: 16 };

  it("llevan su rótulo junto al último de ellos", () => {
    const { rotuloTramo, marcas } = planear({ tramo });
    expect(rotuloTramo).toMatchObject({ lineas: ["del 12 al 16 de", "enero"], lado: expect.any(String) });
    // Y no se cuela entre las licitaciones.
    expect(marcas.map((m) => m.cierre.id)).toEqual(["EXP-1"]);
  });

  it.each([
    ["un portátil", PORTATIL],
    ["un teléfono", TELEFONO],
  ])("en %s cae en la curva del último, y no en la de otro día", (_nombre, medidas) => {
    const { rotuloTramo, curvas, ex, ey } = planear({ tramo, medidas });
    const enPantalla = new Map(curvas.map((xy, dia) => [dia, xy.map((c, i) => c * (i % 2 ? ey : ex))]));
    expect(diaCercano(enPantalla, rotuloTramo!.x, rotuloTramo!.y, Infinity)).toBe(16);
  });

  it("sin tramo o sin sitio, no", () => {
    expect(planear().rotuloTramo).toBeNull();
    expect(planear({ tramo, medidas: { ...PORTATIL, ocupado: TODO } }).rotuloTramo).toBeNull();
  });
});
