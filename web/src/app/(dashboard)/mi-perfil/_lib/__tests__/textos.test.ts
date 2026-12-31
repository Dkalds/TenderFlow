/** Lo que «Qué busco» y Mi cuenta dicen con palabras. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fraseDeCuenta, type Sesion } from "../cuenta";
import { type Encaje, importeYPlazo, rotuloDeArreglo, textoDeHallazgo, veredicto } from "../textos";

beforeEach(() => vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-31T10:00:00") }));
afterEach(() => vi.useRealTimers());

const ENCAJE = {
  id_externo: "L1",
  encaje: "para_ti",
  palabras: ["sap", "abap"],
  cpvs: ["72267100"],
  excluida: null,
  ccaa: "Galicia",
  fuera: null,
  arreglo: null,
} as unknown as Encaje;

describe("veredicto", () => {
  it.each<[Partial<Encaje>, string]>([
    [{}, "Es para ti, por sap, abap y el CPV 72267100."],
    [{ encaje: "sin_coincidencia" }, "No lleva ninguna de tus palabras ni tus CPV."],
    [{ encaje: "zona" }, "Es de Galicia, fuera de donde trabajas."],
    [{ encaje: "importe_max", cpvs: [] }, "Encaja por sap y abap, pero pasa de tu máximo."],
    [{ encaje: "importe_min", cpvs: [], palabras: ["sap"] }, "Encaja por sap, pero no llega a tu mínimo."],
    [{ encaje: "excluida", excluida: "licencias" }, "La quita «licencias», que no quieres ver."],
    // Lo que el perfil no arregla manda sobre el encaje.
    [{ fuera: "descartada" }, "La descartaste, así que no sale en tu Radar."],
  ])("%j", (cambio, dicho) => {
    expect(veredicto({ ...ENCAJE, ...cambio })).toBe(dicho);
  });
});

describe("rotuloDeArreglo", () => {
  it("dice qué hace el botón, también cuando el arreglo es quitar el límite", () => {
    expect(rotuloDeArreglo({ campo: "palabra", valor: "nómina" })).toBe("Añadir nómina");
    expect(rotuloDeArreglo({ campo: "importe_max", valor: 15_000_000 })).toMatch(/^Subirlo a 15/);
    expect(rotuloDeArreglo({ campo: "importe_max", valor: null })).toBe("Quitar el máximo");
    expect(rotuloDeArreglo({ campo: "importe_min", valor: null })).toBe("Quitar el mínimo");
  });
});

describe("importeYPlazo", () => {
  it("dice lo que falta y no inventa lo que no se publicó", () => {
    expect(importeYPlazo(null, null)).toBe("Sin importe");
    expect(importeYPlazo(null, "2026-12-31")).toBe("Sin importe · cierra hoy");
    expect(importeYPlazo(null, "2027-01-01")).toBe("Sin importe · queda 1 día");
    expect(importeYPlazo(null, "2026-12-01")).toBe("Sin importe · cerrada");
  });
});

describe("textoDeHallazgo", () => {
  it("da la cifra y su arreglo", () => {
    expect(textoDeHallazgo({ codigo: "palabra_amplia", termino: "servicios", cuenta: 71 }, 127)).toEqual({
      titulo: "«servicios» trae de todo",
      detalle: "71 de tus 127 entran solo por esa palabra.",
      accion: "Quitarla",
    });
    expect(textoDeHallazgo({ codigo: "palabra_sin_abiertas", termino: "abap", cuenta: 0 }, 9).detalle).toBe(
      "Ninguna abierta la lleva en el título.",
    );
    expect(textoDeHallazgo({ codigo: "palabra_sin_abiertas", termino: "abap", cuenta: 1 }, 9).detalle).toBe(
      "Salió 1 en el último año.",
    );
    // Sin un paso por encima, el arreglo es quitarlo.
    expect(textoDeHallazgo({ codigo: "importe_max_corto", termino: "sap", cuenta: 2, subir_a: null }, 9).accion).toBe(
      "Quitar el máximo",
    );
  });
});

describe("fraseDeCuenta", () => {
  const sesion = (dias: number, actual = false) =>
    ({
      id: `hace-${dias}`,
      actual,
      user_agent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) Safari/18.0",
      last_seen_at: new Date(Date.now() - dias * 86_400_000).toISOString(),
    }) as Sesion;

  it("primero el segundo paso; después, la sesión más olvidada", () => {
    expect(fraseDeCuenta(false, [sesion(0, true)])).toEqual({
      primera: "Falta el segundo paso.",
      segunda: "Lo demás está en orden.",
    });
    expect(fraseDeCuenta(false, [sesion(20)]).segunda).toBe("Y hay una sesión olvidada.");
    expect(fraseDeCuenta(true, [sesion(15), sesion(40)])).toMatchObject({
      primera: "Hay una sesión olvidada.",
      segunda: expect.stringMatching(/^Safari en macOS, hace (40 días|1 mes)/),
    });
  });

  it("no llama olvidada a la tuya ni a una reciente, y sin la lista no afirma nada de ellas", () => {
    expect(fraseDeCuenta(true, [sesion(40, true), sesion(13)]).primera).toBe("Todo en orden.");
    expect(fraseDeCuenta(true, undefined)).toEqual({ primera: "Segundo paso activado.", segunda: null });
    expect(fraseDeCuenta(false, undefined).segunda).toBeNull();
  });
});
