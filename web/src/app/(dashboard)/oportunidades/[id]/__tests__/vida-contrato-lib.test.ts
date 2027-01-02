/** La vida del contrato: qué hitos salen, en qué orden y en cuántos años se parte. */
import { describe, expect, it } from "vitest";
import { fraseDeVida, sitiosDe, sobreLaAdjudicacion, vidaDe, type ContratoPublicado } from "../_lib/vida-contrato";
import { LIENZO } from "../_lib/rio-ficha";
import { oportunidad } from "../../__tests__/oportunidad";

const AHORA = Date.parse("2026-12-31T10:00:00Z");
const ANUNCIO: ContratoPublicado = {
  fecha_publicacion: "2026-11-23",
  fecha_limite: "2027-01-08T22:59:00Z",
  fecha_inicio: "2027-03-31",
  fecha_fin: null,
};
const pursuit = (cambios: Parameters<typeof oportunidad>[0] = {}) =>
  oportunidad({ tender_deadline: "2027-01-08T22:59:00Z", expected_award: null, ...cambios });
const vida = (licitacion: Partial<ContratoPublicado> = {}, cambios: Parameters<typeof oportunidad>[0] = {}) =>
  vidaDe({ licitacion: { ...ANUNCIO, ...licitacion }, pursuit: pursuit(cambios), ahora: AHORA });
const claves = (v: ReturnType<typeof vida>) => v.hitos.map(({ clave }) => clave);
const plano = (texto: string | null | undefined) => texto?.replaceAll("\u00a0", " ");

const ESTIMADA = { fecha: "2027-02-25", metodo: "estimacion", n: 14, p25: "2027-02-10", p75: "2027-04-03" } as const;

describe("vidaDe", () => {
  it("pone las fechas en su orden, con hoy en su sitio y el año solo si no es este", () => {
    const { hitos } = vida();
    expect(hitos.map(({ fecha, que }) => plano(`${fecha}: ${que}`))).toEqual([
      "23 nov: Publicada",
      "31 dic: Hoy",
      "8 ene 2027: Cierra",
      "31 mar 2027: Empieza",
    ]);
  });

  it.each([
    [60, "MON", ["Año 1", "Año 2", "Año 3", "Año 4", "Año 5"]],
    [2, "ANN", ["Año 1", "Año 2"]],
    [730, "DAY", ["Año 1", "Año 2"]],
    // Con un año bisiesto por medio sobra un día, no un año.
    [366, "DAY", ["366 días"]],
    [1461, "DAY", ["Año 1", "Año 2", "Año 3", "Año 4"]],
    [45, "DAY", ["45 días"]],
    [6, "MON", ["6 meses"]],
    [10, "ANN", ["Años 1 a 2", "Años 3 a 4", "Años 5 a 6", "Años 7 a 8", "Años 9 a 10"]],
  ])("parte %s %s en sus años", (duracion_valor, duracion_unidad, titulos) => {
    expect(vida({ duracion_valor, duracion_unidad }).tramos.map(({ titulo }) => titulo)).toEqual(titulos);
  });

  it.each([
    ["2026-12-31", "Cierra"],
    ["2026-12-31T09:00:00Z", "Cerró"],
    ["2026-12-30", "Cerró"],
  ])("con el plazo en %s dice «%s»", (tender_deadline, que) => {
    expect(vida({}, { tender_deadline }).hitos.find(({ clave }) => clave === "cierre")?.que).toBe(que);
  });

  it("un sistema dinámico vivo no cerró con el plazo de su primera fase", () => {
    const publicado = { fecha_limite: "2026-03-01" };
    expect(claves(vida(publicado, { tender_deadline: null }))).toContain("cierre");
    expect(claves(vida(publicado, { tender_deadline: null, admite_empresas: true }))).not.toContain("cierre");
  });

  it("el último año a medias dice cuánto le queda", () => {
    expect(vida({ duracion_valor: 18, duracion_unidad: "MON" }).tramos[1]).toMatchObject({
      titulo: "Año 2",
      detalle: "6 meses",
      anos: 0.5,
    });
  });

  it("sin duración usa las dos fechas y, sin ellas, no inventa años", () => {
    const conFin = vida({ fecha_fin: "2029-03-31" });
    expect(conFin.duracion).toBe("24 meses");
    expect(plano(conFin.tramos.at(-1)?.detalle)).toBe("Acaba el 31 mar 2029");
    expect(vida()).toMatchObject({ tramos: [], anos: null, duracion: null });
  });

  it("la adjudicación estimada va como intervalo; la publicada, con su día", () => {
    const estimada = vida({}, { expected_award: ESTIMADA }).hitos.find(({ clave }) => clave === "adjudicacion");
    expect(estimada).toMatchObject({ fecha: "feb a abr 2027", que: "Adjudicación estimada" });
    const hito = vida({}, { expected_award: { ...ESTIMADA, metodo: "hito" } }).hitos.find(
      ({ clave }) => clave === "adjudicacion",
    );
    expect(hito).toMatchObject({ fecha: "25 feb 2027", que: "Se adjudica" });
  });

  it("con el contrato en marcha, hoy cae en su año", () => {
    const marcha = vida(
      { fecha_publicacion: "2025-01-10", fecha_inicio: "2025-06-01", duracion_valor: 3, duracion_unidad: "ANN" },
      { status: "won", tender_deadline: "2025-02-10T12:00:00Z" },
    );
    expect(claves(marcha)).toEqual(["publicada", "cierre", "inicio"]);
    expect(marcha.tramos.map(({ hoy }) => hoy)).toEqual([false, true, false]);
    expect(marcha.hitos.at(-1)?.que).toBe("Empezó");
  });

  it("un inicio que ya pasó sin adjudicar no ha empezado nada", () => {
    const parada = vida({ fecha_inicio: "2026-12-01", duracion_valor: 1, duracion_unidad: "ANN" });
    expect(parada.hitos.find(({ clave }) => clave === "inicio")?.que).toBe("Empezaba");
    expect(claves(parada)).toContain("hoy");
    expect(parada.tramos[0].hoy).toBe(false);
  });
});

describe("sitiosDe", () => {
  it("reparte todo el ancho sin salirse, y el contrato se lleva al menos la mitad", () => {
    const sitios = sitiosDe(vida({ duracion_valor: 18, duracion_unidad: "MON" }));
    const [uno, dos] = sitios.tramos;
    expect(sitios.hitos).toHaveLength(4);
    expect(sitios.hitos[3]).toBeLessThan(uno.desde);
    expect(dos.hasta).toBeLessThan(LIENZO.ancho);
    expect(dos.hasta - uno.desde).toBeGreaterThan(LIENZO.ancho * 0.45);
    // Medio año mide la mitad que uno entero.
    expect((uno.hasta - uno.desde) / (dos.hasta - dos.desde)).toBeCloseTo(2);
  });

  it("apretado, cada fecha conserva sitio para su rótulo aunque el contrato sea largo", () => {
    const larga = vida({ duracion_valor: 6, duracion_unidad: "ANN" }, { expected_award: ESTIMADA });
    const [uno, dos] = sitiosDe(larga, true).hitos;
    expect(larga.hitos).toHaveLength(5);
    // A 768 px de pantalla el lienzo mide la mitad.
    expect((dos - uno) / 2).toBeGreaterThan(70);
  });
});

describe("fraseDeVida", () => {
  const frase = (licitacion: Partial<ContratoPublicado>, cambios: Parameters<typeof oportunidad>[0] = {}) => {
    const { primera, segunda } = fraseDeVida(
      vida(licitacion, cambios),
      { ...ANUNCIO, ...licitacion },
      pursuit(cambios),
    );
    return [primera, plano(segunda)];
  };
  const DOS = { duracion_valor: 2, duracion_unidad: "ANN" };
  const lote = (numero: string) => ({ numero });

  it.each([
    ["sin lotes", DOS, {}, ["2 años de contrato.", "Empieza el 31 mar 2027."]],
    ["con lotes", { ...DOS, lotes: [lote("1"), lote("2")] }, {}, ["2 años de contrato.", "Repartido en 2 lotes."]],
    [
      "para un lote",
      { ...DOS, lotes: [lote("1"), lote("2")] },
      { lote_numero: "2" },
      ["2 años de contrato.", "Solo el lote 2."],
    ],
    ["sin nada", { fecha_inicio: null }, {}, ["No dice cuánto dura.", undefined]],
  ])("%s", (_caso, licitacion, cambios, esperada) => {
    expect(frase(licitacion, cambios)).toEqual(esperada);
  });
});

describe("sobreLaAdjudicacion", () => {
  it("dice con qué se estima, o que el inicio publicado no la espera", () => {
    const cambios = { expected_award: ESTIMADA };
    expect(sobreLaAdjudicacion(vida({}, cambios), pursuit(cambios))).toBe(
      "La adjudicación se estima con 14 anteriores de este órgano.",
    );
    expect(plano(sobreLaAdjudicacion(vida({ fecha_inicio: "2027-01-18" }, cambios), pursuit(cambios)))).toMatch(
      /^El anuncio pone el inicio el 18 ene 2027, antes/,
    );
    expect(sobreLaAdjudicacion(vida(), pursuit())).toBeNull();
  });
});
