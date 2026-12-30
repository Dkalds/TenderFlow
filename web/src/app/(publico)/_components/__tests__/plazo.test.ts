import { describe, expect, it, vi } from "vitest";

import { plazoPresentacion } from "../plazo";

/**
 * Lo que fijan estos tests es el veredicto, no el formato.
 *
 * El riesgo que cubren es asimétrico: anunciar como abierto un plazo cerrado
 * manda a alguien a preparar una oferta imposible, y anunciar como cerrado uno
 * que sigue vivo le quita una oportunidad real. Por eso hay un caso por cada
 * lado de la medianoche española y uno para el valor que no se puede
 * interpretar, donde la respuesta correcta es callarse y no cerrar nada.
 */
describe("plazoPresentacion", () => {
  const HOY = new Date("2026-08-28T10:00:00+02:00");
  const de = (fecha_limite: string | null | undefined, ahora = HOY, estado: string | null = null) =>
    plazoPresentacion({ fecha_limite, estado }, ahora);

  it("no inventa plazo si el anuncio no trae fecha límite", () => {
    expect(de(null)).toBeNull();
    expect(de(undefined)).toBeNull();
    expect(de("")).toBeNull();
  });

  it("da por abierto lo que vence más adelante, con los días que quedan", () => {
    expect(de("2026-12-31")).toEqual({
      fecha: "31 dic 2026",
      vencido: false,
      cerradoPorEstado: false,
      resto: "quedan 125 días",
      urgente: false,
    });
  });

  it("da por cerrado lo que venció, sin contar días", () => {
    expect(de("2026-03-03")).toEqual({
      fecha: "3 mar 2026",
      vencido: true,
      cerradoPorEstado: false,
      resto: null,
      urgente: false,
    });
  });

  it("mantiene abierto el plazo que vence hoy", () => {
    // El día de cierre todavía se puede presentar oferta, y con ISR el
    // veredicto se hornea hasta una hora antes de que nadie lo lea.
    expect(de("2026-08-28")).toMatchObject({ fecha: "28 ago 2026", vencido: false });
  });

  it("con hora publicada, lo que cerró esta mañana ya no «cierra hoy»", () => {
    expect(de("2026-08-28T09:00:00+02:00")).toMatchObject({ vencido: true, resto: null });
    expect(de("2026-08-28T14:00:00+02:00")).toMatchObject({ vencido: false, resto: "cierra hoy" });
  });

  it.each([
    ["2026-08-28", "cierra hoy", true],
    ["2026-08-29", "cierra mañana", true],
    ["2026-08-30", "quedan 2 días", true],
    ["2026-09-04", "quedan 7 días", true],
    ["2026-09-05", "quedan 8 días", false],
  ])("de %s dice «%s», con peso solo a siete días o menos", (fecha, resto, urgente) => {
    expect(de(fecha)).toMatchObject({ resto, urgente });
  });

  it("dice los mismos días a cualquier hora del día", () => {
    // La página se regenera cada hora: contando por horas, la misma licitación
    // cambiaría de «quedan 2 días» a «cierra mañana» a media tarde.
    for (const hora of ["00:00:00", "10:00:00", "23:59:59"]) {
      expect(de("2026-08-30T14:00:00+02:00", new Date(`2026-08-28T${hora}+02:00`))?.resto).toBe("quedan 2 días");
    }
  });

  it("no pierde un día al cruzar el cambio de hora", () => {
    // El 25 de octubre de 2026 tiene 25 horas en Madrid.
    expect(de("2026-10-26", new Date("2026-10-24T23:30:00+02:00"))?.resto).toBe("quedan 2 días");
  });

  it("resuelve la medianoche en la zona española, no en el UTC del runtime", () => {
    // 00:30 en Madrid es todavía el 27 en UTC. Si la comparación usara la zona
    // del runtime de Next, un plazo que cerró el 27 seguiría anunciándose vivo.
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

  it("entiende el formato heredado DD/MM/YYYY de las filas antiguas", () => {
    expect(de("03/03/2026")).toMatchObject({ fecha: "3 mar 2026", vencido: true });
    expect(de("30/08/2026")).toMatchObject({ resto: "quedan 2 días" });
  });

  it("ante un valor ilegible no declara cerrado nada ni cuenta días", () => {
    expect(de("pendiente")).toMatchObject({ fecha: "pendiente", vencido: false, resto: null, urgente: false });
  });
});
