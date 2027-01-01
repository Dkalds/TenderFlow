import { expect, it } from "vitest";

import { zonaHhi } from "../_hooks/mercado-segmentos";

it("las zonas del HHI usan los umbrales 1.500 y 2.500, con el umbral dentro de la zona de arriba", () => {
  expect([1499, 1500, 2499, 2500].map(zonaHhi)).toEqual(["competitivo", "moderado", "moderado", "concentrado"]);
});
