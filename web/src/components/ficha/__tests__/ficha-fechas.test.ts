/** Las fechas de la ficha: duración de la ejecución y calendario del expediente. */
import { describe, expect, it } from "vitest";
import { duracionLegible, hitosDelExpediente, mesesDeEjecucion } from "@/components/ficha/ficha-fechas";

// Explícito: lo que se pinta depende del día, y atado al reloj el test caducaría solo.
const HOY = new Date("2026-10-05T10:00:00Z");

describe("mesesDeEjecucion", () => {
  it.each([
    ["2027-01-01", "2028-12-31", 24],
    ["2027-01-01", "2027-07-01", 6],
    [null, "2028-12-31", null],
    ["2027-01-01", undefined, null],
    ["no es fecha", "2028-12-31", null],
    ["2028-12-31", "2027-01-01", null],
  ])("de %s a %s → %s", (inicio, fin, meses) => {
    expect(mesesDeEjecucion(inicio, fin)).toBe(meses);
  });
});

describe("hitosDelExpediente", () => {
  const completa = {
    fecha_publicacion: "2026-09-22",
    fecha_limite: "2026-10-13",
    fecha_inicio: "2027-01-01",
    fecha_fin: "2028-12-31",
  };

  it("coloca «hoy» entre las fechas, en orden, y el límite lleva su urgencia y los días que quedan", () => {
    const hitos = hitosDelExpediente(completa, HOY);
    expect(hitos.map((hito) => hito.clave)).toEqual(["publicacion", "hoy", "limite", "inicio", "fin"]);
    expect(hitos.map((hito) => hito.pasado)).toEqual([true, true, false, false, false]);
    expect(hitos[2]).toMatchObject({ banda: "medio", plazo: "8 d para cierre" });
  });

  it("una fecha límite vencida queda detrás de «hoy» y lo dice", () => {
    const hitos = hitosDelExpediente({ ...completa, fecha_limite: "2026-10-01" }, HOY);
    expect(hitos.map((hito) => hito.clave)).toEqual(["publicacion", "limite", "hoy", "inicio", "fin"]);
    expect(hitos[1]).toMatchObject({ banda: "pasado", plazo: expect.stringMatching(/^Vencida hace/) });
  });

  it("en un SDA lo que pasó es su primera fase, salvo en TED", () => {
    const sda = { ...completa, fecha_limite: "2026-10-01", sistema_contratacion: "sda" as const };
    const limite = hitosDelExpediente({ ...sda, fuente: "placsp" }, HOY)[1];
    expect(limite).toMatchObject({ clave: "limite", etiqueta: "Fin de la primera fase" });
    expect(limite.plazo).toBeUndefined();
    expect(hitosDelExpediente({ ...sda, fuente: "ted" }, HOY)[1].plazo).toMatch(/^Vencida hace/);
  });

  it("no estima las fechas que faltan, y con menos de dos reales no hay calendario", () => {
    const sinEjecucion = { ...completa, fecha_inicio: null, fecha_fin: null };
    expect(hitosDelExpediente(sinEjecucion, HOY).map((hito) => hito.clave)).toEqual(["publicacion", "hoy", "limite"]);
    expect(hitosDelExpediente({ ...sinEjecucion, fecha_limite: null }, HOY)).toEqual([]);
  });
});

describe("duracionLegible", () => {
  it.each([
    [3, "ANN", "3 años"],
    [1, "ANN", "1 año"],
    [18, "MON", "18 meses"],
    [1, "MON", "1 mes"],
    [90, "DAY", "90 días"],
    [1.5, "ANN", "1,5 años"],
    // Una unidad desconocida va con su código.
    [2, "HUR", "2 HUR"],
    [null, "ANN", null],
    [0, "ANN", null],
    [3, null, null],
  ])("%s %s → %s", (valor, unidad, texto) => {
    expect(duracionLegible(valor, unidad)).toBe(texto);
  });
});
