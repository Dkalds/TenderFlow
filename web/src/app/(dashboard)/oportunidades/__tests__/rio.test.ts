/** Lo que el río afirma: el ancho del agua es el dato, a una sola escala, y nunca se corta ni se sale. */
import { describe, expect, it } from "vitest";
import type { Embudo } from "../_lib/embudo";
import {
  anchosDelRio,
  cauce,
  dique,
  DIQUE_X,
  eje,
  LIENZO,
  rotulosQueCaben,
  sitiosDeBoyas,
  TRAMO_DECISION,
} from "../_lib/rio";
import { brazosDe, rioResultados, rioResultadosMovil, sitioDePresentadas } from "../_lib/rio-resultados";

describe("río de «En juego»", () => {
  it("todas las fases van a la misma escala, la mayor que respeta el tope de cada tramo", () => {
    const anchos = anchosDelRio([100, 200, 400, 100, 50, 0]);
    expect(anchos[2] / anchos[0]).toBeCloseTo(4);
    expect(anchos[3]).toBeCloseTo(anchos[0]);
    expect(anchos[2]).toBeCloseTo(78);
  });

  it("lo ganado de siempre no aplasta las fases: se queda en su tope y ellas conservan su escala", () => {
    const sinGanar = anchosDelRio([100, 200, 400, 100, 50, 0]);
    const conHistorico = anchosDelRio([100, 200, 400, 100, 50, 40_000]);
    expect(conHistorico.slice(0, 5)).toEqual(sinGanar.slice(0, 5));
    expect(conHistorico[5]).toBe(78);
    // Sin nada abierto, lo ganado sigue llegando al mar.
    expect(anchosDelRio([0, 0, 0, 0, 0, 500])[5]).toBe(78);
  });

  it("una fase vacía deja un hilo: el cauce no se corta", () => {
    expect(anchosDelRio([0, 0, 0, 0, 0, 0]).every((ancho) => ancho > 0)).toBe(true);
    expect(cauce(anchosDelRio([0, 0, 0, 0, 0, 0]))).not.toContain("NaN");
  });

  it("el dique está al final de Decisión y sobresale del agua de los dos lados", () => {
    const anchos = anchosDelRio([10, 20, 30, 60, 5, 0]);
    const { y, alto } = dique(anchos);
    expect(DIQUE_X).toBeGreaterThan(TRAMO_DECISION.x + TRAMO_DECISION.ancho);
    expect(alto / 2).toBeGreaterThan(Math.max(anchos[2], anchos[3]));
    expect(y + alto / 2).toBeCloseTo(eje(DIQUE_X));
  });

  it.each([1, 3, 8])("%i boyas quedan dentro de su tramo y del lienzo, con agua ancha o estrecha", (cuantas) => {
    for (const ancho of [78, 3]) {
      const sitios = sitiosDeBoyas([ancho, ancho, ancho, ancho, ancho, ancho], 2, cuantas);
      expect(sitios).toHaveLength(cuantas);
      for (const { x, y, dentro, bajoOrilla } of sitios) {
        expect(x).toBeGreaterThan(TRAMO_DECISION.x);
        expect(x).toBeLessThan(DIQUE_X);
        expect(Math.abs(y - eje(x))).toBeLessThanOrEqual(ancho);
        // Fuera del agua, el rótulo baja hasta tierra.
        if (!dentro) expect(bajoOrilla).toBeGreaterThan(ancho);
        expect(y + bajoOrilla).toBeLessThan(LIENZO.alto);
      }
    }
  });

  it("los rótulos que quedan a la vista no se pisan ni cruzan el dique, aunque los nombres sean largos", () => {
    const hilo = anchosDelRio([0, 0, 0, 0, 0, 0]);
    const [, cualificacion, decision, oferta] = [0, 1, 2, 3].map((fase) => sitiosDeBoyas(hilo, fase, 2));
    const caben = rotulosQueCaben([...decision, ...cualificacion, ...oferta]);
    const tramos = [...caben].map(({ desde }) => [desde, desde + 136]).sort(([a], [b]) => a - b);
    tramos.slice(1).forEach(([desde], i) => expect(desde).toBeGreaterThan(tramos[i][1]));
    expect(tramos.every(([desde, hasta]) => hasta <= DIQUE_X || desde > DIQUE_X)).toBe(true);
    // Las dos que esperan decisión se quedan el sitio; la vecina de la fase anterior lo cede.
    expect(decision.every((sitio) => caben.has(sitio))).toBe(true);
    expect(caben.has(cualificacion[1])).toBe(false);
  });
});

const EMBUDO: Embudo = {
  identificadas: 40,
  presentadas: 14,
  enJuego: 16,
  retiradas: 10,
  esperan: 4,
  ganadas: 3,
  perdidas: 5,
  desiertas: 2,
};
const NADA: Embudo = {
  identificadas: 0,
  presentadas: 0,
  enJuego: 0,
  retiradas: 0,
  esperan: 0,
  ganadas: 0,
  perdidas: 0,
  desiertas: 0,
};
const suma = (brazos: object) => Object.values(brazos).reduce((total: number, ancho: number) => total + ancho, 0);

describe("río de «Resultados»", () => {
  it("los brazos suman el tronco: cada oportunidad está en uno y solo en uno", () => {
    const brazos = brazosDe(EMBUDO, "ancho");
    expect(suma(brazos)).toBeCloseTo(126);
    expect(brazos.enJuego / brazos.esperan).toBeCloseTo(4);
    // Las desiertas bajan con las perdidas: tampoco llegaron al mar.
    expect(brazos.perdidas / brazos.esperan).toBeCloseTo(7 / 4);
    expect(suma(brazosDe(EMBUDO, "movil"))).toBeCloseTo(119);
  });

  it("una entre quinientas se ve, y un brazo vacío no se dibuja", () => {
    const brazos = brazosDe({ ...NADA, identificadas: 500, enJuego: 499, ganadas: 1, presentadas: 1 }, "ancho");
    expect(brazos.ganadas).toBeGreaterThan(2);
    const rio = rioResultados(brazos);
    expect(rio.ganadas).not.toBe("");
    expect(rio.perdidas).toBe("");
    expect(rio.retiradas).toBe("");
  });

  it("sin ninguna no sale ningún trazo roto", () => {
    for (const rio of [rioResultados(brazosDe(NADA, "ancho")), rioResultadosMovil(brazosDe(NADA, "movil"))]) {
      expect(JSON.stringify(rio)).not.toMatch(/NaN|Infinity|null/);
    }
  });

  it("el rótulo de las presentadas va sobre su agua si cabe, y si no se aparta del brazo mayor", () => {
    const con = (cambios: Partial<Embudo>) => sitioDePresentadas(brazosDe({ ...NADA, ...cambios }, "ancho")).y;
    const enSuAgua = con({ identificadas: 10, perdidas: 8, enJuego: 2 });
    expect(con({ identificadas: 20, perdidas: 2, enJuego: 18 })).toBeGreaterThan(enSuAgua);
    expect(con({ identificadas: 20, perdidas: 2, retiradas: 18 })).toBeLessThan(enSuAgua);
  });
});
