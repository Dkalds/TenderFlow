import { describe, expect, it } from "vitest";

import { diaCorto, opcionesDeTramo, tramoDe } from "../tramo";

const SIN_FECHAS = { desde: null, hasta: null };
const hoy = "2026-12-29";

it("diaCorto dice el año solo cuando el día no basta", () => {
  expect(diaCorto("2026-12-04", hoy)).toBe("4 dic");
  expect(diaCorto("2027-02-28T10:00:00", hoy)).toBe("28 feb");
  expect(diaCorto("2025-12-30", hoy)).toBe("30 dic 2025");
});

describe("tramoDe", () => {
  it("pide doce meses justos, con hoy dentro", () => {
    expect(tramoDe("12m", { delAmbito: SIN_FECHAS, acotado: true, hoy }).params).toEqual({
      fecha_desde: "2025-12-30",
      fecha_hasta: hoy,
    });
  });

  it("un año en curso se compara con las mismas fechas del anterior y lo dice", () => {
    const enCurso = tramoDe("2026", { delAmbito: SIN_FECHAS, acotado: true, hoy });
    expect(enCurso.params).toEqual({ fecha_desde: "2026-01-01", fecha_hasta: hoy });
    expect(enCurso.columnas).toEqual(["2026", "2025, mismas fechas"]);
    const cerrado = tramoDe("2025", { delAmbito: SIN_FECHAS, acotado: true, hoy });
    expect(cerrado.params.fecha_hasta).toBe("2025-12-31");
    expect(cerrado.antes).toBe("en 2024");
  });

  it("respeta las fechas del ámbito y no acota el mercado entero", () => {
    expect(tramoDe("2026", { delAmbito: { desde: "2026-02-01", hasta: null }, acotado: true, hoy }).params).toEqual({});
    const entero = tramoDe("12m", { delAmbito: SIN_FECHAS, acotado: false, hoy });
    expect(entero).toMatchObject({ params: {}, antes: null });
  });

  it("ofrece los doce meses y los tres últimos años", () => {
    expect(opcionesDeTramo(hoy).map((o) => o.value)).toEqual(["12m", "2026", "2025", "2024"]);
  });
});
