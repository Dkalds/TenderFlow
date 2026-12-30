import { describe, expect, it, vi } from "vitest";

import { enPlazoDelHub, plazoPresentacion } from "../plazo";

it("un índice de hubs atrasado no da más en plazo que anuncios tiene la página", () => {
  expect(enPlazoDelHub({ en_plazo: 12 }, [], 9)).toBe(9);
  expect(enPlazoDelHub({ en_plazo: 4 }, [], 9)).toBe(4);
});

describe("plazoPresentacion", () => {
  const HOY = new Date("2026-08-28T10:00:00+02:00");
  const de = (fecha_limite: string | null | undefined, ahora = HOY, estado: string | null = null) =>
    plazoPresentacion({ fecha_limite, estado }, ahora);

  it.each([null, undefined, ""])("no inventa plazo si la fecha límite es %j", (valor) => {
    expect(de(valor)).toBeNull();
  });

  it.each([
    ["lo que vence más adelante está abierto", "2026-12-31", "31 dic 2026", false, "quedan 125 días", false],
    ["lo que venció está cerrado", "2026-03-03", "3 mar 2026", true, null, false],
    // El día de cierre todavía se puede presentar oferta.
    ["lo que vence hoy sigue abierto", "2026-08-28", "28 ago 2026", false, "cierra hoy", true],
    ["con hora, lo que cerró esta mañana ya cerró", "2026-08-28T09:00:00+02:00", "28 ago 2026", true, null, false],
    ["con hora, lo de esta tarde no", "2026-08-28T14:00:00+02:00", "28 ago 2026", false, "cierra hoy", true],
    ["mañana es mañana", "2026-08-29", "29 ago 2026", false, "cierra mañana", true],
    ["a siete días lleva peso", "2026-09-04", "4 sept 2026", false, "quedan 7 días", true],
    ["a ocho días no", "2026-09-05", "5 sept 2026", false, "quedan 8 días", false],
    ["entiende el DD/MM/YYYY de las filas antiguas", "03/03/2026", "3 mar 2026", true, null, false],
    ["y cuenta sus días", "30/08/2026", "30 ago 2026", false, "quedan 2 días", true],
    ["ante un valor ilegible no declara cerrado nada", "pendiente", "pendiente", false, null, false],
  ])("%s", (_caso, valor, fecha, vencido, resto, urgente) => {
    expect(de(valor)).toEqual({ fecha, vencido, cerradoPorEstado: false, resto, urgente });
  });

  it("dice los mismos días a cualquier hora del día", () => {
    // Contando por horas, la misma licitación cambiaría a «cierra mañana» a media tarde.
    for (const hora of ["00:00:00", "10:00:00", "23:59:59"]) {
      expect(de("2026-08-30T14:00:00+02:00", new Date(`2026-08-28T${hora}+02:00`))?.resto).toBe("quedan 2 días");
    }
  });

  it("no pierde un día al cruzar el cambio de hora", () => {
    // El 25 de octubre de 2026 tiene 25 horas en Madrid.
    expect(de("2026-10-26", new Date("2026-10-24T23:30:00+02:00"))?.resto).toBe("quedan 2 días");
  });

  it("resuelve la medianoche en la zona española, no en el UTC del runtime", () => {
    // 00:30 en Madrid es todavía el 27 en UTC.
    const madrugada = new Date("2026-08-28T00:30:00+02:00");

    expect(de("2026-08-27", madrugada)?.vencido).toBe(true);
    expect(de("2026-08-28", madrugada)).toMatchObject({ vencido: false, resto: "cierra hoy" });
    expect(de("2026-08-28", new Date("2026-08-27T23:59:00+02:00"))?.resto).toBe("cierra mañana");
  });

  it.each(["Asia/Tokyo", "America/Lima", "UTC"])("una fecha sin hora es el mismo día leída desde %s", (zona) => {
    vi.stubEnv("TZ", zona);
    expect(new Date(2026, 0, 1).getTimezoneOffset()).toBe({ "Asia/Tokyo": -540, "America/Lima": 300, UTC: 0 }[zona]);
    expect(de("2026-08-29T00:00:00")).toMatchObject({ fecha: "29 ago 2026", resto: "cierra mañana" });
    vi.unstubAllEnvs();
  });

  it.each(["ADJ", "ANUL", "RES", "AGR", "EJEC", "ADJ "])(
    "no promete días en estado %s aunque la fecha no haya pasado",
    (estado) => {
      expect(de("2026-08-30", HOY, estado)).toMatchObject({
        vencido: false,
        cerradoPorEstado: true,
        resto: null,
        urgente: false,
      });
    },
  );

  it("un estado que la fuente estrene cuenta como abierto", () => {
    expect(de("2026-08-30", HOY, "ADM")).toMatchObject({ cerradoPorEstado: false, resto: "quedan 2 días" });
  });
});
