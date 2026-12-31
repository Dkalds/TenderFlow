/** CU-52 — a qué concursos se llega, y a cuáles se llegaría con lo que se marca. */
import { describe, expect, it } from "vitest";
import {
  type Alcance,
  type Concurso,
  estadoCon,
  fachadaDe,
  faltasDe,
  loQueAbre,
  seEncienden,
  titularDeAlcance,
} from "../alcance";

const concurso = (id_externo: string, estado: Concurso["estado"], ...faltan: [string, string[]][]): Concurso => ({
  id_externo,
  titulo: id_externo,
  estado,
  faltan: faltan.map(([requisito, con]) => ({ requisito, motivo: "", con })),
  por_comprobar: 0,
});

const CONCURSOS = [
  concurso("cumple", "cumple"),
  concurso("ens", "falta", ["ENS", ["cert:ens"]]),
  concurso("ens-y-iso", "falta", ["ENS", ["cert:ens"]], ["ISO 14001", ["cert:iso"]]),
  concurso("sin-remedio", "falta", ["ENS", ["cert:ens"]], ["Clasificación", []]),
  concurso("sin-leer", "sin_leer"),
];

const alcance = (cambio: Partial<Alcance> = {}): Alcance => ({
  organization_id: 7,
  declarada: true,
  total: 5,
  cumple: 1,
  sin_leer: 1,
  por_comprobar: 0,
  truncado: false,
  tecnologias: [{ tecnologia: "SAP", cumple: 1, licitaciones: CONCURSOS }],
  opciones: [{ id: "cert:ens", nombre: "ENS, categoría media", abre: 1, piden: 3 }],
  ...cambio,
});

describe("¿y si tuvieras…?", () => {
  it("una ventana se enciende solo cuando está resuelto todo lo que le falta", () => {
    const ens = new Set(["cert:ens"]);
    expect(CONCURSOS.map((c) => estadoCon(c, ens))).toEqual(["cumple", "encendida", "falta", "falta", "sin_leer"]);
    expect(seEncienden(CONCURSOS, new Set(["cert:ens", "cert:iso"]))).toBe(2);
  });

  it("lo que abre una opción cuenta con las que ya están marcadas, y no cambia al marcarla", () => {
    expect(loQueAbre(CONCURSOS, new Set(), "cert:iso")).toBe(0);
    expect(loQueAbre(CONCURSOS, new Set(["cert:ens"]), "cert:iso")).toBe(1);
    expect(loQueAbre(CONCURSOS, new Set(["cert:ens", "cert:iso"]), "cert:iso")).toBe(1);
  });

  it("ordena lo que falta por los concursos que cierra", () => {
    expect(faltasDe(CONCURSOS)).toEqual([
      { requisito: "ENS", concursos: 3 },
      { requisito: "Clasificación", concursos: 1 },
      { requisito: "ISO 14001", concursos: 1 },
    ]);
  });
});

describe("titularDeAlcance", () => {
  const nada = new Set<string>();

  it("dice hasta dónde llega hoy y hasta dónde con la mejor opción, o con lo marcado", () => {
    expect(titularDeAlcance(alcance(), nada)).toEqual({
      primera: "Puedes presentarte a 1 de 5.",
      segunda: "Con ENS, categoría media, a 2.",
      espera: true,
    });
    expect(titularDeAlcance(alcance(), new Set(["cert:ens"])).segunda).toBe("Así llegarías a 2.");
  });

  it("no promete nada si ninguna opción abre un concurso más", () => {
    expect(titularDeAlcance(alcance({ opciones: [] }), nada)).toEqual({ primera: "Puedes presentarte a 1 de 5." });
  });

  it("sin nada declarado no dice que la empresa no llegue: pide declararlo", () => {
    const { primera, segunda } = titularDeAlcance(alcance({ declarada: false, cumple: 0 }), nada);
    expect(primera).toBe("Hay 5 concursos abiertos de lo tuyo.");
    expect(segunda).toMatch(/^Di qué acredita/);
  });

  it.each<[string, Partial<Alcance>]>([
    ["Todavía no llegas a ninguno de los 5.", { cumple: 0, sin_leer: 0 }],
    ["Te falta algo en 2 de los 5.", { cumple: 0, sin_leer: 2, por_comprobar: 1 }],
    ["Hay 5 concursos abiertos de lo tuyo. Nada te frena todavía, pero", { cumple: 0, sin_leer: 3, por_comprobar: 2 }],
    ["Hay 5 concursos abiertos de lo tuyo. Aún no sabemos qué piden sus pliegos.", { cumple: 0, sin_leer: 5 }],
  ])("un pliego sin leer o por comprobar no cuenta como uno al que no se llegue: «%s»", (dice, cambio) => {
    const { primera, segunda = "" } = titularDeAlcance(alcance({ opciones: [], ...cambio }), nada);
    expect(`${primera} ${segunda}`).toContain(dice);
  });

  it("distingue no tener tecnologías de no tener concursos", () => {
    expect(titularDeAlcance(alcance({ tecnologias: [], total: 0 }), nada).primera).toBe("¿Qué vende tu empresa?");
    expect(titularDeAlcance(alcance({ total: 0 }), nada).primera).toBe("Ahora no hay concursos abiertos de lo tuyo.");
  });
});

it("cada concurso tiene su ventana dentro del edificio, y el primero está abajo", () => {
  for (const cuantos of [1, 5, 12, 40]) {
    const { ancho, alto, ventanas } = fachadaDe(cuantos);
    expect(ventanas).toHaveLength(cuantos);
    expect(new Set(ventanas.map(({ x, y }) => `${x},${y}`)).size).toBe(cuantos);
    for (const { x, y } of ventanas) {
      expect(x + 38).toBeLessThan(ancho);
      expect(y).toBeGreaterThan(0);
      expect(y + 42).toBeLessThan(alto);
    }
    expect(ventanas[0].y).toBe(Math.max(...ventanas.map(({ y }) => y)));
  }
});
