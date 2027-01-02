/** Dónde cae cada cosa, sobre las curvas de verdad y a tamaños de pantalla reales. */
import { describe, expect, it } from "vitest";
import { COSTA_ALTA, COSTA_ANCHA } from "@/generated/costa-curvas";
import {
  chocan,
  colocar,
  diaCercano,
  SEPARACION_ROTULO,
  type Caja,
  type MarcaColocada,
  type MarcaPorColocar,
} from "../carta";

/** Los cierres de cada día de un mercado real, de hoy a 29 días. */
const DENSIDAD = [
  17, 9, 2, 1, 28, 31, 6, 34, 52, 38, 6, 3, 42, 45, 67, 33, 40, 8, 4, 29, 26, 24, 30, 19, 3, 2, 15, 18, 14, 11,
];
const cierres = new Map(DENSIDAD.map((n, dia) => [dia, n]));

/** El titular con su botón, el filtro y la ficha, como los mide `useMedidas`. */
const PORTATIL = { carta: COSTA_ANCHA, ancho: 1348, alto: 640 };
const PORTATIL_TAPADO: Caja[] = [
  { x0: 0, y0: 0, x1: 1348, y1: 44 },
  { x0: 20, y0: 58, x1: 320, y1: 192 },
  { x0: 20, y0: 196, x1: 336, y1: 280 },
  { x0: 20, y0: 286, x1: 236, y1: 350 },
  { x0: 20, y0: 558, x1: 320, y1: 620 },
  { x0: 975, y0: 274, x1: 1328, y1: 620 },
];
const TELEFONO = { carta: COSTA_ALTA, ancho: 390, alto: 893 };
const TELEFONO_TAPADO: Caja[] = [
  { x0: 8, y0: 12, x1: 291, y1: 102 },
  { x0: 8, y0: 98, x1: 324, y1: 156 },
  { x0: 8, y0: 156, x1: 224, y1: 220 },
  { x0: 8, y0: 631, x1: 277, y1: 667 },
  { x0: 8, y0: 710, x1: 382, y1: 805 },
  { x0: 0, y0: 801, x1: 390, y1: 893 },
];

const marca = (id: string, dias: number, ancho = 130, alto = 36): MarcaPorColocar => ({
  id,
  dias,
  rotulo: { ancho, alto },
  esCierre: true,
});
const MARCAS = [marca("hoy", 0), marca("a", 4), marca("b", 7), marca("c", 8), marca("d", 14), marca("lejos", 45)];

const alrededor = (x: number, y: number, r: number): Caja => ({ x0: x - r, y0: y - r, x1: x + r, y1: y + r });
const enPares = (xy: readonly number[]) =>
  Array.from({ length: xy.length / 2 }, (_, i): [number, number] => [xy[2 * i], xy[2 * i + 1]]);

/** Lo que pinta `marca.tsx`: la figura y, a su lado o debajo, el rótulo. */
function cajaDelNombre({ id, x, y, lado }: MarcaColocada, marcas: readonly MarcaPorColocar[]): Caja[] {
  const { ancho, alto } = marcas.find((m) => m.id === id)!.rotulo;
  if (!lado) return [];
  if (lado === "abajo") return [{ x0: x - ancho / 2, y0: y + 19, x1: x + ancho / 2, y1: y + 19 + alto }];
  const x0 = lado === "der" ? x + SEPARACION_ROTULO : x - SEPARACION_ROTULO - ancho;
  return [{ x0, y0: y - alto / 2, x1: x0 + ancho, y1: y + alto / 2 }];
}

/** La orilla, con un punto cada dos píxeles o menos. */
function orilla({ carta, ancho, alto }: typeof PORTATIL): [number, number][] {
  const vertices = enPares(carta.curvas[0]).map(([x, y]) => [(x * ancho) / carta.ancho, (y * alto) / carta.alto]);
  return vertices.slice(1).flatMap(([bx, by], i) => {
    const [ax, ay] = vertices[i];
    const pasos = Math.ceil(Math.hypot(bx - ax, by - ay) / 2);
    return Array.from({ length: pasos + 1 }, (_, k): [number, number] => [
      ax + ((bx - ax) * k) / pasos,
      ay + ((by - ay) * k) / pasos,
    ]);
  });
}

describe.each([
  ["un portátil", PORTATIL, PORTATIL_TAPADO],
  ["un portátil con la barra de desplazamiento a la vista", { ...PORTATIL, ancho: 1274 }, PORTATIL_TAPADO],
  ["un teléfono", TELEFONO, TELEFONO_TAPADO],
])("en %s", (_nombre, pantalla, ocupado) => {
  const { ancho, alto } = pantalla;
  const carta = colocar({ ...pantalla, ocupado, marcas: MARCAS, cierres, contar: "b" });
  const fuera = (c: Caja) => c.x0 < 0 || c.y0 < 0 || c.x1 > ancho || c.y1 > alto;
  const cajas = carta.marcas.flatMap((m) => [alrededor(m.x, m.y, 17), ...cajaDelNombre(m, MARCAS)]);

  it("todas las marcas tienen sitio y nombre, dentro del mapa y sin pisarse ni pisar lo ocupado", () => {
    expect(carta.marcas.map(({ id }) => id)).toEqual(MARCAS.map(({ id }) => id));
    expect(carta.marcas.filter(({ lado }) => lado == null)).toEqual([]);
    expect(cajas.filter((caja, i) => fuera(caja) || chocan(caja, [...ocupado, ...cajas.slice(0, i)]))).toEqual([]);
  });

  it("los puntos no salen del mapa ni pisan una marca, un nombre o lo ocupado", () => {
    const puntos = [...carta.puntos.values()].flatMap(enPares).map(([x, y]) => alrededor(x, y, 4));
    // Todos los días tienen alguno, también donde uno vale por varias.
    expect([...carta.puntos.keys()]).toEqual([...cierres.keys()]);
    expect(puntos.filter((punto) => fuera(punto) || chocan(punto, [...ocupado, ...cajas]))).toEqual([]);
  });

  it("solo lo que cierra hoy escribe su nombre encima de la orilla", () => {
    const trazo = orilla(pantalla).map(([x, y]) => alrededor(x, y, 1));
    // Lo de estos tres días es lo que cae pegado a ella.
    for (const marcas of [MARCAS, [marca("a", 1)], [marca("a", 2)], [marca("a", 3)]]) {
      const deOtroDia = colocar({ ...pantalla, ocupado, marcas, cierres }).marcas.filter(({ id }) => id !== "hoy");
      expect(deOtroDia).not.toEqual([]);
      expect(deOtroDia.flatMap((m) => cajaDelNombre(m, marcas)).filter((caja) => chocan(caja, trazo))).toEqual([]);
    }
  });
});

describe("los puntos", () => {
  const cuantos = (puntos: ReadonlyMap<number, readonly number[]>) => [...puntos.values()].map((xy) => xy.length / 2);
  /** Los cierres de cada día que no llevan nombre. */
  const sinNombre = (marcas: readonly MarcaPorColocar[]) =>
    DENSIDAD.map((n, dia) => n - marcas.filter(({ dias }) => dias === dia).length);

  it.each([
    ["un portátil, con todo encima", { ...PORTATIL, ocupado: PORTATIL_TAPADO, marcas: MARCAS }],
    ["un portátil estrecho", { ...PORTATIL, ancho: 1274, ocupado: PORTATIL_TAPADO, marcas: MARCAS }],
  ])("son tantos como cierres sin nombre tiene cada día en %s", (_nombre, pantalla) => {
    const { porPunto, puntos } = colocar({ ...pantalla, cierres });
    expect(porPunto).toBe(1);
    expect(cuantos(puntos)).toEqual(sinNombre(pantalla.marcas));
  });

  it("donde no caben, cada uno vale por varias: las mismas en todos los días", () => {
    const { porPunto, puntos } = colocar({ ...TELEFONO, ocupado: TELEFONO_TAPADO, marcas: MARCAS, cierres });
    expect(porPunto).toBeGreaterThan(1);
    expect(cuantos(puntos)).toEqual(sinNombre(MARCAS).map((n) => Math.ceil(n / porPunto)));
  });

  // Las que recomienda el Radar además de las tres primeras, como mucho, repartidas por el mes.
  const SUELTAS = Array.from({ length: 21 }, (_, i) => ({ id: `s${i}`, dias: [13, 14, 8, 4, 9, 20, 27][i % 7] }));

  it.each([
    ["un portátil", { ...PORTATIL, ocupado: PORTATIL_TAPADO }, 21],
    ["un teléfono", { ...TELEFONO, ocupado: TELEFONO_TAPADO }, 11],
  ])("en %s las marcas sin nombre no hacen que cada uno valga por más", (_nombre, pantalla, alMenos) => {
    const solas = colocar({ ...pantalla, marcas: MARCAS, cierres, contar: "b" });
    const juntas = colocar({ ...pantalla, marcas: MARCAS, sueltas: SUELTAS, cierres, contar: "b" });
    expect(juntas.porPunto).toBe(solas.porPunto);
    expect(juntas.marcas.slice(0, MARCAS.length)).toEqual(solas.marcas);

    const sueltas = juntas.marcas.slice(MARCAS.length);
    expect(sueltas.length).toBeGreaterThanOrEqual(alMenos);
    // La que no cabe se queda contada en los puntos de su día.
    const sinMarca = [...MARCAS, ...SUELTAS.filter(({ id }) => sueltas.some((m) => m.id === id))];
    expect(cuantos(juntas.puntos)).toEqual(
      DENSIDAD.map((n, dia) => Math.ceil((n - sinMarca.filter(({ dias }) => dias === dia).length) / solas.porPunto)),
    );
    // Con lo demás y entre ellas, lo que pide el dedo; con los puntos, que no se monten.
    const conNombre = solas.marcas.flatMap((m) => [alrededor(m.x, m.y, 17), ...cajaDelNombre(m, MARCAS)]);
    const dedos = sueltas.map(({ x, y }) => alrededor(x, y, 12));
    expect(dedos.filter((caja, i) => chocan(caja, [...pantalla.ocupado, ...conNombre, ...dedos.slice(0, i)]))).toEqual(
      [],
    );
    const figuras = sueltas.map(({ x, y }) => alrededor(x, y, 7));
    const puntos = [...juntas.puntos.values()].flatMap(enPares).map(([x, y]) => alrededor(x, y, 4));
    expect(puntos.filter((punto) => chocan(punto, figuras))).toEqual([]);
  });

  it("la que se queda sin sitio para su marca vuelve a contar en los puntos", () => {
    const cinco = new Map([[14, 5]]);
    const libre = { ...PORTATIL, cierres: cinco, ocupado: [] };
    const sitio = colocar({ ...libre, marcas: [marca("a", 14)] }).marcas[0];
    expect(cuantos(colocar({ ...libre, marcas: [marca("a", 14)] }).puntos)).toEqual([4]);
    // Solo queda libre una rendija de la curva: cabe un punto y no una marca.
    const rendija = [
      { x0: 0, y0: 0, x1: PORTATIL.ancho, y1: sitio.y - 8 },
      { x0: 0, y0: sitio.y + 8, x1: PORTATIL.ancho, y1: PORTATIL.alto },
    ];
    const { marcas, puntos, porPunto } = colocar({ ...libre, ocupado: rendija, marcas: [marca("a", 14)] });
    expect(marcas).toEqual([]);
    expect(cuantos(puntos)).toEqual([Math.ceil(5 / porPunto)]);
  });

  it("con mucho mercado se aprietan todos a la vez, y nunca se montan", () => {
    const vacia = { ...PORTATIL, ocupado: PORTATIL_TAPADO, marcas: [] };
    const conPocos = colocar({ ...vacia, cierres: new Map([[14, 3]]) });
    const conMuchos = colocar({ ...vacia, cierres });
    expect(conMuchos.cada).toBeLessThan(conPocos.cada);
    for (const { cada, puntos } of [conPocos, conMuchos]) {
      const saltos = [...puntos.values()].flatMap((xy) =>
        enPares(xy)
          .slice(1)
          .map(([x, y], i) => Math.hypot(x - xy[2 * i], y - xy[2 * i + 1])),
      );
      // Una curva cerrada acorta la cuerda; el dibujo del punto mide poco más de media separación.
      expect(Math.min(...saltos)).toBeGreaterThan(cada * 0.55);
    }
  });

  it("un día tapado entero no obliga a agrupar los demás", () => {
    const dos = new Map([
      [0, 3],
      [14, 30],
    ]);
    const soloElPrimero = { x0: 0, y0: 0, x1: PORTATIL.ancho, y1: PORTATIL.alto };
    const abierto = colocar({ ...PORTATIL, ocupado: [], marcas: [], cierres: dos });
    // Se tapa la orilla entera, que en este dibujo queda a la izquierda de la curva del día 14.
    const xs = enPares(abierto.puntos.get(14)!).map(([x]) => x);
    const tapado = colocar({
      ...PORTATIL,
      ocupado: [{ ...soloElPrimero, x1: Math.min(...xs) - 12 }],
      marcas: [],
      cierres: dos,
    });
    expect(tapado.puntos.has(0)).toBe(false);
    expect(tapado.porPunto).toBe(1);
    expect(tapado.puntos.get(14)).toHaveLength(60);
  });

  it("un día sin cierres o más allá de la carta no dibuja nada", () => {
    const vacios = new Map([
      [3, 0],
      [31, 4],
    ]);
    expect(colocar({ ...PORTATIL, ocupado: [], marcas: [], cierres: vacios }).puntos.size).toBe(0);
  });
});

describe("las marcas", () => {
  const libre = { ...PORTATIL, ocupado: PORTATIL_TAPADO, cierres: new Map<number, number>() };

  it("la primera elige sitio: las que vienen detrás no la mueven", () => {
    const sola = colocar({ ...libre, marcas: MARCAS.slice(1, 2) });
    expect(colocar({ ...libre, marcas: MARCAS.slice(1) }).marcas[0]).toEqual(sola.marcas[0]);
  });

  it("sin sitio para el nombre se queda el punto, y sin sitio para nada no sale", () => {
    expect(colocar({ ...libre, marcas: [marca("a", 7, 5000)] }).marcas).toEqual([
      expect.objectContaining({ id: "a", lado: null }),
    ]);
    const tapado = [{ x0: 0, y0: 0, x1: PORTATIL.ancho, y1: PORTATIL.alto }];
    expect(colocar({ ...libre, ocupado: tapado, marcas: MARCAS }).marcas).toEqual([]);
  });
});

describe("la cuenta de los días", () => {
  const portatil = { ...PORTATIL, ocupado: PORTATIL_TAPADO };
  const telefono = { ...TELEFONO, ocupado: TELEFONO_TAPADO };
  const rumboA = (dias: number, contar?: string, pantalla = portatil) =>
    colocar({ ...pantalla, marcas: [marca("a", dias)], cierres, contar });

  it.each([
    ["un portátil", portatil, 8],
    ["un teléfono", telefono, 15],
  ])("en %s va de la orilla a la marca, del derecho y con los puntos apartados", (_nombre, pantalla, dias) => {
    const { rumbo, marcas, puntos } = rumboA(dias, "a", pantalla);
    const { desde, hasta, giro } = rumbo!;
    expect(orilla(pantalla).some(([x, y]) => Math.hypot(x - desde[0], y - desde[1]) < 2)).toBe(true);
    // Se para antes de pisar la marca.
    expect(Math.hypot(marcas[0].x - hasta[0], marcas[0].y - hasta[1])).toBeCloseTo(19);
    expect(Math.abs(giro)).toBeLessThanOrEqual(90);

    const numero = alrededor((desde[0] + hasta[0]) / 2, (desde[1] + hasta[1]) / 2, 30);
    expect([...puntos.values()].flatMap(enPares).filter(([x, y]) => chocan(alrededor(x, y, 1), [numero]))).toEqual([]);
  });

  it("solo sale si hay distancia para escribirla y alguien la pide", () => {
    expect(rumboA(1, "a").rumbo).toBeNull();
    expect(rumboA(8).rumbo).toBeNull();
    expect(rumboA(8, "otra").rumbo).toBeNull();
  });
});

describe("diaCercano", () => {
  const puntos = new Map([
    [3, [10, 10, 10, 60]],
    [5, [40, 10]],
  ]);

  it.each([
    ["el más próximo de los que alcanza", 28, 10, 34, 5],
    ["cualquiera de los puntos del día", 12, 55, 16, 3],
    ["nada si está más lejos que el radio", 10, 30, 16, null],
    ["nada justo en el radio", 40, 26, 16, null],
  ])("da %s", (_caso, x, y, radio, dia) => {
    expect(diaCercano(puntos, x, y, radio)).toBe(dia);
  });
});
