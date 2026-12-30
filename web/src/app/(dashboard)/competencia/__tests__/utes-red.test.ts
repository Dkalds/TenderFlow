/**
 * La disposición de la red de alianzas (`_hooks/utes-red.ts`): solo coloca lo que
 * la API mandó, no depende del orden en que lleguen los pares, y elegir una
 * empresa resalta sus alianzas sin tocar ninguna cifra.
 */
import { describe, expect, it } from "vitest";

import type { Schemas } from "@/lib/api-types";

import { RED_ALTO, RED_ANCHO, disponerRed, marcarSeleccion } from "../_hooks/utes-red";

type SocioPar = Schemas["UTESocioPar"];

const par = (empresa_a: string, empresa_b: string, contratos: number, importe = contratos * 1_000_000): SocioPar => ({
  empresa_a,
  empresa_b,
  contratos,
  importe,
});

/** ACME es el nodo con más pares; DELTA y EPSILON forman una isla aparte. */
const PARES: SocioPar[] = [
  par("ACME", "BETA", 9),
  par("ACME", "GAMMA", 4),
  par("ACME", "ZETA", 2),
  par("BETA", "GAMMA", 3),
  par("DELTA", "EPSILON", 5),
];

const RED = disponerRed(PARES);
const { nodos: NODOS, aristas: ARISTAS } = RED;

describe("disponerRed", () => {
  it("sin pares no hay nada que colocar", () => {
    expect(disponerRed([])).toEqual({ nodos: [], aristas: [] });
  });

  it("un nodo por empresa: la de más pares, sus socios del más repetido al menos, y la isla al final", () => {
    expect(NODOS.map((n) => n.nombre)).toEqual(["ACME", "BETA", "GAMMA", "ZETA", "DELTA", "EPSILON"]);
  });

  it("reparte ese orden de arriba abajo, una a la derecha y la siguiente a la izquierda", () => {
    const [acme, beta, gamma, zeta, delta, epsilon] = NODOS;
    expect(NODOS.map((n) => n.ancla)).toEqual(["start", "end", "start", "end", "start", "end"]);
    expect(acme.y).toBeLessThan(gamma.y);
    expect(beta.y).toBeLessThan(zeta.y);
    expect(gamma.y).toBeLessThan(delta.y);
    // El par suelto queda enfrentado: sus dos empresas a la misma altura.
    expect(delta.y).toBe(epsilon.y);
    expect(delta.x).toBeGreaterThan(epsilon.x);
  });

  it("coloca lo mismo llegue como llegue la lista", () => {
    expect(disponerRed([...PARES].reverse()).nodos).toEqual(NODOS);
    const volteados = PARES.map((p) => par(p.empresa_b, p.empresa_a, p.contratos, p.importe));
    expect(disponerRed(volteados).nodos).toEqual(NODOS);
  });

  it("deja los nodos dentro del lienzo, sin dos en el mismo sitio, y cada etiqueta hacia fuera", () => {
    for (const nodo of NODOS) {
      expect(nodo.x).toBeGreaterThan(0);
      expect(nodo.x).toBeLessThan(RED_ANCHO);
      expect(nodo.y).toBeGreaterThan(0);
      expect(nodo.y).toBeLessThan(RED_ALTO);
      // A la derecha la etiqueta empieza en el nodo; a la izquierda acaba en él.
      const aLaDerecha = nodo.x > RED_ANCHO / 2;
      expect(nodo.ancla).toBe(aLaDerecha ? "start" : "end");
      expect(Math.sign(nodo.etiquetaX - nodo.x)).toBe(aLaDerecha ? 1 : -1);
    }
    expect(new Set(NODOS.map((n) => `${n.x},${n.y}`)).size).toBe(NODOS.length);
  });

  it.each(["start", "end"])("deja cada etiqueta del lado «%s» en su propia línea", (ancla) => {
    // Veinte pares sueltos son cuarenta empresas: el peor caso que da la API.
    const { nodos } = disponerRed(Array.from({ length: 20 }, (_, i) => par(`A${i}`, `B${i}`, 1)));
    const alturas = nodos
      .filter((n) => n.ancla === ancla)
      .map((n) => n.y)
      .sort((a, b) => a - b);
    expect(alturas).toHaveLength(20);
    const separaciones = alturas.slice(1).map((y, i) => y - alturas[i]);
    expect(Math.min(...separaciones)).toBeGreaterThanOrEqual(14);
  });

  it("recorta la etiqueta de un nombre largo y conserva el nombre entero", () => {
    const largo = "INDRA SOLUCIONES TECNOLOGIAS DE LA INFORMACION";
    const { nodos } = disponerRed([par(largo, "BETA", 2)]);
    const etiquetaDe = (nombre: string) => nodos.find((n) => n.nombre === nombre)!.etiqueta;
    expect(etiquetaDe(largo)).toMatch(/…$/);
    expect(etiquetaDe(largo).length).toBeLessThan(largo.length);
    expect(etiquetaDe("BETA")).toBe("BETA");
  });

  it("traza una arista por par, de nodo a nodo y con las cifras de la API", () => {
    const cifras = ARISTAS.map(({ a, b, contratos, importe }) => ({ empresa_a: a, empresa_b: b, contratos, importe }));
    expect(cifras).toEqual(PARES);
    const posicion = new Map(NODOS.map((n) => [n.nombre, [n.x, n.y]]));
    for (const arista of ARISTAS) {
      expect([arista.x1, arista.y1]).toEqual(posicion.get(arista.a));
      expect([arista.x2, arista.y2]).toEqual(posicion.get(arista.b));
      // A una décima: las coordenadas se redondean para no arrastrar decimales.
      expect(Math.abs(arista.medioX - (arista.x1 + arista.x2) / 2)).toBeLessThanOrEqual(0.1);
      expect(Math.abs(arista.medioY - (arista.y1 + arista.y2) / 2)).toBeLessThanOrEqual(0.1);
    }
    expect(new Set(ARISTAS.map((a) => a.clave)).size).toBe(ARISTAS.length);
  });

  it("engorda la línea con las UTE firmadas, hasta un tope", () => {
    const { aristas } = disponerRed([par("A", "B", 1), par("A", "C", 5), par("A", "D", 400)]);
    const [una, cinco, muchas] = aristas.map((a) => a.grosor);
    expect(una).toBeLessThan(cinco);
    expect(cinco).toBeLessThan(muchas);
    expect(muchas).toBeLessThanOrEqual(12);
    // Un par con una sola UTE se queda fino aunque sea el máximo del ámbito.
    expect(disponerRed([par("A", "B", 1)]).aristas[0].grosor).toBeLessThan(3);
  });
});

describe("marcarSeleccion", () => {
  // «YA NO ESTÁ»: al cambiar el ámbito, la empresa elegida deja de tener pares.
  it.each([null, "YA NO ESTÁ"])("con %j elegida no queda nada marcado", (elegida) => {
    const marcada = marcarSeleccion(RED, elegida);
    expect(marcada.elegida).toBeNull();
    expect(marcada.nodos.every((n) => n.estado === "normal")).toBe(true);
    expect(marcada.aristas.every((a) => a.estado === "normal")).toBe(true);
  });

  it("resalta la elegida, sus socios y sus líneas, y atenúa lo demás", () => {
    const marcada = marcarSeleccion(RED, "BETA");
    expect(marcada.elegida).toBe("BETA");
    expect(Object.fromEntries(marcada.nodos.map((n) => [n.nombre, n.estado]))).toEqual({
      ACME: "socio",
      BETA: "elegido",
      GAMMA: "socio",
      ZETA: "atenuado",
      DELTA: "atenuado",
      EPSILON: "atenuado",
    });
    expect(marcada.aristas.map((a) => [a.a, a.b, a.estado])).toEqual([
      ["ACME", "BETA", "resaltada"],
      ["ACME", "GAMMA", "atenuada"],
      ["ACME", "ZETA", "atenuada"],
      ["BETA", "GAMMA", "resaltada"],
      ["DELTA", "EPSILON", "atenuada"],
    ]);
  });
});
