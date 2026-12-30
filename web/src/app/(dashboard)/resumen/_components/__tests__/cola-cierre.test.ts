import { describe, it, expect } from "vitest";
import {
  cierresEnVentana,
  filasQueCaben,
  fraseSinHora,
  plazoEnVentana,
  textoPlazo,
} from "@/app/(dashboard)/resumen/_components/cola-cierre-data";
import { esNueva } from "@/app/(dashboard)/resumen/_components/types";
import type { LicitacionSummary } from "@/lib/api-types";

const AHORA = Date.parse("2026-09-06T12:00:00Z");

function lic(id: string, limite: string | null, extra: Partial<LicitacionSummary> = {}) {
  return { id_externo: id, fecha_limite: limite, ...extra } as LicitacionSummary;
}

describe("plazoEnVentana", () => {
  it("redondea hacia abajo: un plazo que se agota no regala tiempo", () => {
    // 9 h 50 min son «9 h», no «10 h».
    expect(plazoEnVentana("2026-09-06T21:50:00Z", AHORA)).toEqual({ dias: 0, horas: 9 });
  });

  it("con la hora ya pasada sale de la cola: nadie llega ya a presentarse", () => {
    expect(plazoEnVentana("2026-09-06T11:59:00Z", AHORA)).toBeNull();
    expect(plazoEnVentana("2026-09-05T12:00:00Z", AHORA)).toBeNull();
  });

  it("se abstiene sin fecha o con fecha ilegible", () => {
    expect(plazoEnVentana(null, AHORA)).toBeNull();
    expect(plazoEnVentana(undefined, AHORA)).toBeNull();
    expect(plazoEnVentana("mañana por la tarde", AHORA)).toBeNull();
  });

  it("sin hora publicada cuenta por días, de hoy a pasado mañana", () => {
    const dias = ["05", "06", "07", "08", "09"].map((d) => plazoEnVentana(`2026-09-${d}`, AHORA)?.dias);
    expect(dias).toEqual([undefined, 0, 1, 2, undefined]);
    // Una medianoche sin zona es una fecha sola, no una hora.
    expect(plazoEnVentana("2026-09-06T00:00:00", AHORA)).toEqual({ dias: 0, horas: null });
  });

  it("de madrugada el día es el español, no el de UTC", () => {
    // 00:10 del 7 en Madrid; en UTC todavía es 6.
    const madrugada = Date.parse("2026-09-06T22:10:00Z");
    expect(plazoEnVentana("2026-09-06", madrugada)).toBeNull();
    expect(plazoEnVentana("2026-09-07", madrugada)).toEqual({ dias: 0, horas: null });
    expect(plazoEnVentana("2026-09-06T22:30:00+00:00", madrugada)).toEqual({ dias: 0, horas: 0 });
  });
});

describe("textoPlazo", () => {
  it("dice horas solo si las hay, y nunca «0 h»", () => {
    expect(textoPlazo({ dias: 0, horas: 5 })).toBe("5 h");
    expect(textoPlazo({ dias: 0, horas: 0 })).toBe("menos de 1 h");
    expect([0, 1, 2].map((dias) => textoPlazo({ dias, horas: null }))).toEqual(["hoy", "mañana", "pasado mañana"]);
  });
});

describe("fraseSinHora", () => {
  it("cuenta por día lo que el reloj no puede situar", () => {
    const hoy = { dias: 0, horas: null };
    const manana = { dias: 1, horas: null };
    expect(fraseSinHora([hoy, hoy, manana])).toBe("2 hoy y 1 mañana, sin hora publicada");
    expect(fraseSinHora([{ dias: 0, horas: 3 }, hoy, manana])).toBe("1 más hoy y 1 mañana, sin hora publicada");
    expect(fraseSinHora([{ dias: 0, horas: 3 }])).toBeNull();
  });
});

describe("cierresEnVentana", () => {
  it("ordena por plazo ascendente, no por el orden en que llegan", () => {
    // El endpoint ordena por fecha_publicacion y no acepta `fecha_limite` en
    // `sort`: si esto no ordenase, la tarjeta enseñaría cuatro cualesquiera.
    const filas = cierresEnVentana(
      [lic("C", "2026-09-08T12:00:00Z"), lic("A", "2026-09-06T21:00:00Z"), lic("B", "2026-09-07T12:00:00Z")],
      AHORA,
    );
    expect(filas.map((f) => f.id)).toEqual(["A", "B", "C"]);
    expect(filas.map((f) => f.horas)).toEqual([9, 24, 48]);
  });

  it("lo que no trae hora va al final de su día, no el primero", () => {
    const filas = cierresEnVentana(
      [lic("MAÑANA", "2026-09-07T08:00:00Z"), lic("HOY", "2026-09-06"), lic("TARDE", "2026-09-06T17:00:00Z")],
      AHORA,
    );
    expect(filas.map((f) => f.id)).toEqual(["TARDE", "HOY", "MAÑANA"]);
  });

  it("descarta las que no traen fecha límite legible", () => {
    // Una fila sin plazo no puede ocupar sitio en una lista que ordena por
    // plazo: no se sabe dónde va.
    const filas = cierresEnVentana([lic("SIN", null), lic("OK", "2026-09-07T12:00:00Z")], AHORA);
    expect(filas.map((f) => f.id)).toEqual(["OK"]);
  });

  it("deja fuera lo que pasa de 48 h, aunque sea por un minuto", () => {
    // La petición corta por día y trae algún cierre de más allá de la ventana.
    const items = [lic("DENTRO", "2026-09-08T12:00:00Z"), lic("FUERA", "2026-09-08T12:01:00Z")];
    expect(cierresEnVentana(items, AHORA).map((f) => f.id)).toEqual(["DENTRO"]);
  });

  it("cae a un guion cuando falta el órgano, y no a «undefined»", () => {
    const [fila] = cierresEnVentana([lic("X", "2026-09-07T12:00:00Z")], AHORA);
    expect(fila.organo).toBe("—");
    expect(fila.titulo).toBe("X");
  });
});

describe("esNueva", () => {
  it("marca lo publicado en el corte o después", () => {
    const corte = "2026-09-01T10:00:00Z";
    expect(esNueva("2026-09-02T00:00:00Z", corte)).toBe(true);
    // El límite entra: el backend cuenta con `>=`, y marcar con `>` dejaría
    // fuera de la tabla una fila que el recuento sí incluyó.
    expect(esNueva(corte, corte)).toBe(true);
    expect(esNueva("2026-08-31T23:59:00Z", corte)).toBe(false);
  });

  it("sin corte no marca nada", () => {
    // Usuario sin `last_login`: el endpoint devuelve `desde: null` y la tabla
    // se queda sin marcas, que es la salida segura — marcar algunas y otras no
    // se leería como «éstas no son nuevas».
    expect(esNueva("2026-09-02T00:00:00Z", null)).toBe(false);
    expect(esNueva("2026-09-02T00:00:00Z", undefined)).toBe(false);
  });

  it("se abstiene con fechas ilegibles en cualquiera de los dos lados", () => {
    expect(esNueva("no es una fecha", "2026-09-01T10:00:00Z")).toBe(false);
    expect(esNueva("2026-09-02T00:00:00Z", "tampoco")).toBe(false);
    expect(esNueva(null, "2026-09-01T10:00:00Z")).toBe(false);
  });
});

describe("filasQueCaben", () => {
  it("cuenta las filas enteras de 40 px que entran en el hueco", () => {
    expect(filasQueCaben(240)).toBe(6);
    // Una fila a medias no se pinta: quedaría cortada.
    expect(filasQueCaben(279)).toBe(6);
  });

  it("nunca baja de cuatro, que es lo que se ve en un teléfono", () => {
    expect(filasQueCaben(0)).toBe(4);
    expect(filasQueCaben(120)).toBe(4);
  });
});
