import { describe, expect, it } from "vitest";
import { ABERTURA, arcoDe, cola, costa, distancia, entornar, franjas, LAMPARA, repartir, sitio, tierra } from "../faro";

describe("la geometría del faro", () => {
  it("cuanto más falta para el cierre, más lejos queda, y a partir de seis semanas ya no se aleja", () => {
    const lejos = [0, 7, 14, 30, 42].map(distancia);
    expect(lejos).toEqual([...lejos].sort((a, b) => a - b));
    expect(distancia(400)).toBe(distancia(42));
    expect(distancia(-3)).toBe(distancia(0));
  });

  it("los haces se reparten a partes iguales en vertical, a la altura de las placas, y no se pisan", () => {
    const alturas = [0, 1, 2, 3].map((k) => arcoDe(k, 4).map((angulo) => sitio(angulo, 492).y));
    const centros = alturas.map(([arriba, abajo]) => (arriba + abajo) / 2);
    const [techo, suelo] = arcoDe(0, 1).map((angulo) => sitio(angulo, 492).y);
    const paso = (suelo - techo) / 4;
    centros.slice(1).forEach((centro, i) => expect(centro - centros[i]).toBeCloseTo(paso, 0));
    alturas.slice(1).forEach(([arriba], i) => expect(arriba).toBeGreaterThan(alturas[i][1]));
  });

  it("uno solo ocupa todo lo que ilumina el faro, centrado en la lámpara", () => {
    const [arriba, abajo] = arcoDe(0, 1);
    expect(arriba).toBeCloseTo(-abajo);
    expect(sitio(0, 100)).toEqual({ x: LAMPARA.x + 100, y: LAMPARA.y });
  });

  it("al abrirse el abanico, un punto sigue en el mismo sitio de su haz y a la misma distancia", () => {
    const [, filo] = arcoDe(0, 1);
    const [, entornado] = arcoDe(0, 1, 0.216);
    const { x, y } = entornar(sitio(filo, 300), Math.sin(0.216) / Math.sin(ABERTURA));
    expect(x).toBeCloseTo(sitio(entornado, 300).x);
    expect(y).toBeCloseTo(sitio(entornado, 300).y);
  });

  it("los puntos con el mismo plazo se separan y ninguno se sale de su haz", () => {
    const arco = arcoDe(1, 3);
    const sitios = repartir([20, 20, 20, 21], arco);
    for (const [i, a] of sitios.entries()) {
      const angulo = Math.atan2(a.y - LAMPARA.y, a.x - LAMPARA.x);
      expect(angulo).toBeGreaterThan(arco[0]);
      expect(angulo).toBeLessThan(arco[1]);
      for (const b of sitios.slice(i + 1)) expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeGreaterThanOrEqual(15);
    }
    // Si no caben, se ponen igual: un punto que falta sería una licitación que falta.
    expect(
      repartir(
        Array.from({ length: 40 }, () => 1),
        arco,
      ),
    ).toHaveLength(40);
  });

  it("con rótulo, cada punto tiene su renglón; al que no le queda sitio se le nota", () => {
    const sitios = repartir([3, 10, 25], arcoDe(0, 1), true);
    expect(sitios.every(({ holgado }) => holgado)).toBe(true);
    const alturas = sitios.map(({ y }) => y).sort((a, b) => a - b);
    alturas.slice(1).forEach((y, i) => expect(y - alturas[i]).toBeGreaterThanOrEqual(21));
    expect(repartir([3, 3, 3, 3, 3], arcoDe(0, 6), true).some(({ holgado }) => !holgado)).toBe(true);
  });

  it("ningún trazo lleva un número que no lo es", () => {
    const trazos = [...franjas(arcoDe(0, 2)), cola(arcoDe(0, 2)), costa(), costa(204), tierra(48)];
    expect(trazos).toHaveLength(8);
    for (const d of trazos) expect(d).not.toMatch(/NaN|undefined|Infinity/);
  });
});
