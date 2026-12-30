import { describe, expect, it } from "vitest";

import { plazoPresentacion } from "../plazo";

describe("plazoPresentacion", () => {
  const HOY = new Date("2026-08-28T10:00:00+02:00");

  it.each([null, undefined, ""])("no inventa plazo si la fecha límite es %j", (valor) => {
    expect(plazoPresentacion(valor, HOY)).toBeNull();
  });

  it.each([
    ["lo que vence más adelante está abierto", "2026-12-31", "31 dic 2026", false],
    ["lo que venció está cerrado", "2026-03-03", "3 mar 2026", true],
    // El día de cierre todavía se puede presentar oferta.
    ["lo que vence hoy sigue abierto", "2026-08-28", "28 ago 2026", false],
    ["entiende el DD/MM/YYYY de las filas antiguas", "03/03/2026", "3 mar 2026", true],
    ["ante un valor ilegible no declara cerrado nada", "pendiente", "pendiente", false],
  ])("%s", (_caso, valor, fecha, vencido) => {
    expect(plazoPresentacion(valor, HOY)).toEqual({ fecha, vencido });
  });

  it("resuelve la medianoche en la zona española, no en el UTC del runtime", () => {
    // 00:30 en Madrid es todavía el 27 en UTC.
    const madrugada = new Date("2026-08-28T00:30:00+02:00");

    expect(plazoPresentacion("2026-08-27", madrugada)?.vencido).toBe(true);
    expect(plazoPresentacion("2026-08-28", madrugada)?.vencido).toBe(false);
  });
});
