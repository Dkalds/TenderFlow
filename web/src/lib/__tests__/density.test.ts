import { expect, it, beforeEach } from "vitest";
import { useDensity, initDensity } from "@/lib/density";

const CLAVE = "lsap:v1:density";

beforeEach(() => {
  useDensity.setState(useDensity.getInitialState());
  localStorage.clear();
});

it("empieza amplia; toggleCompact alterna la densidad y la guarda", () => {
  expect(useDensity.getState().compact).toBe(false);

  useDensity.getState().toggleCompact();
  expect(useDensity.getState().compact).toBe(true);
  expect(localStorage.getItem(CLAVE)).toBe('"compact"');

  useDensity.getState().toggleCompact();
  expect(useDensity.getState().compact).toBe(false);
  expect(localStorage.getItem(CLAVE)).toBe('"normal"');
});

it.each([
  ['"compact"', true],
  ['"normal"', false],
  [null, false],
])("initDensity con %s guardado deja compact = %s", (guardado, compact) => {
  if (guardado) localStorage.setItem(CLAVE, guardado);
  initDensity();
  expect(useDensity.getState().compact).toBe(compact);
});
