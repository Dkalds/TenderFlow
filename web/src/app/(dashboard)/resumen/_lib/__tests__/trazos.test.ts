/** Las curvas y los puntos como trazos de SVG. */
import { expect, it } from "vitest";
import { enPuntos, franja, regla, trazo } from "../trazos";

it("una curva se estira a la pantalla en cada eje por su lado", () => {
  expect(trazo([0, 10, 5, 20.04], 2, 0.5)).toBe("M0.0 5.0L10.0 10.0");
  expect(trazo([], 2, 0.5)).toBe("");
});

it("la franja va por una curva, vuelve por la otra y se cierra", () => {
  expect(franja([0, 0, 0, 9], [5, 0, 5, 9], 1, 1)).toBe("M0.0 0.0L0.0 9.0L5.0 9.0L5.0 0.0Z");
});

it("cada licitación es un punto en un solo trazo", () => {
  expect(enPuntos([1.5, 2, 30, 4])).toBe("M1.5 2h.01M30 4h.01");
  expect(enPuntos([])).toBe("");
});

it("la regla lleva una raya, de través, por cada día que se cruza", () => {
  const enHorizontal = { desde: [0, 0], hasta: [30, 0], giro: 0 } satisfies Parameters<typeof regla>[0];
  // De hoy a dentro de tres días se cruzan dos: las puntas son hoy y el cierre.
  expect(regla(enHorizontal, 3)).toBe("M0 0L30 0M10.0 -5.0L10.0 5.0M20.0 -5.0L20.0 5.0");
  expect(regla(enHorizontal, 1)).toBe("M0 0L30 0");
});
