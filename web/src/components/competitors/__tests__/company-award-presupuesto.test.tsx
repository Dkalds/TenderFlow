/** El presupuesto de una fila del histórico es el que usa su baja: el del lote, no el del expediente. */
import { expect, it } from "vitest";
import { render } from "@testing-library/react";

import { EMPTY, formatCurrency } from "@/lib/utils";

import { CeldaPresupuesto } from "../company-award-presupuesto";

it.each([
  [
    "enseña el presupuesto del lote y, debajo, el del expediente",
    { presupuesto_licitacion: 100_000, presupuesto_comparable: 20_000 },
    [formatCurrency(20_000), `Expediente: ${formatCurrency(100_000)}`],
  ],
  [
    // La base sin IVA y el importe pueden diferir solo en decimales de float4.
    "no repite el expediente si es el mismo número",
    { presupuesto_licitacion: 50_000, presupuesto_comparable: 50_000.000_4 },
    [formatCurrency(50_000)],
  ],
  [
    "sin presupuesto de la baja no lo inventa con el del expediente",
    { presupuesto_licitacion: 80_000 },
    [EMPTY, `Expediente: ${formatCurrency(80_000)}`],
  ],
])("CeldaPresupuesto: %s", (_caso, award, esperado) => {
  const { container } = render(<CeldaPresupuesto award={{ licitacion_id: "L-1", ...award }} />, {
    container: document.body.appendChild(document.createElement("tr")),
  });
  // Tal cual: `formatCurrency` separa el símbolo con un espacio duro.
  expect(Array.from(container.querySelectorAll("td p"), (p) => p.textContent)).toEqual(esperado);
});
