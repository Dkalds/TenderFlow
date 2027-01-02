/** Al crear la empresa, las torres de lo ganado pasan a ser los edificios de lo que hay abierto. */
import { render } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { PrimerDiaEnCurso } from "../../../_hooks/use-primer-dia";
import { Calle } from "../calle";

const animar = vi.fn();
beforeEach(() => {
  animar.mockClear();
  Element.prototype.animate = function (this: Element, ...args) {
    animar(this.closest<HTMLElement>("[data-torre]")?.dataset.torre, ...args);
    return {} as Animation;
  };
  // Lo que mide cada dibujo lo dice su `viewBox`: jsdom no maqueta.
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    return { height: Number(this.getAttribute("viewBox")?.split(" ")[3]) } as DOMRect;
  });
});
afterEach(() => {
  vi.restoreAllMocks();
  Reflect.deleteProperty(Element.prototype, "animate");
});

const abiertos = (tecnologia: string, n: number) => ({
  tecnologia,
  cumple: 0,
  licitaciones: Array.from({ length: n }, (_, i) => ({ id_externo: `${tecnologia}-${i}`, estado: "sin_leer" })),
});
const dia = (creada: number | null) =>
  ({
    creada,
    propuesta: { tecnologias: [{ tecnologia: "SAP", contratos: 2 }] },
    invitadas: null,
    alcance: { data: { total: 13, tecnologias: [abiertos("SAP", 12), abiertos("ORACLE", 1)] } },
  }) as unknown as PrimerDiaEnCurso;

// En estricto, lo que hace `next dev`, React engancha dos veces la calle recién montada.
it.each([
  ["", false],
  [" en modo estricto", true],
])("cada torre crece una vez desde la que había, o desde el suelo; al entrar, ninguna%s", (_caso, reactStrictMode) => {
  const { rerender } = render(<Calle dia={dia(null)} yo="Noa" />, { reactStrictMode });
  expect(animar).not.toHaveBeenCalled();

  rerender(<Calle dia={dia(9)} yo="Noa" />);
  expect(animar).toHaveBeenCalledTimes(2);
  const desde = Object.fromEntries(
    animar.mock.calls.map(([torre, [inicio]]) => [torre, Number(inicio.scale.split(" ")[1])]),
  );
  expect(desde.ORACLE).toBe(0);
  expect(desde.SAP).toBeGreaterThan(0);
  expect(desde.SAP).toBeLessThan(1);
});
