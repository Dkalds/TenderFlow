/** El horario del resumen semanal: se guarda en UTC y se elige en el de quien mira. */
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { aHorarioLocal, aHorarioUtc, proximaEntrega } from "../horario-informe";

// En UTC a propósito: el resultado no puede depender de la zona del runner.
it.each([
  ["el jueves siguiente", 3, "2026-09-17T07:00:00.000Z"],
  ["la semana siguiente si la hora de hoy ya pasó", 1, "2026-09-22T07:00:00.000Z"],
  ["el lunes, que es el 0 (no el domingo)", 0, "2026-09-21T07:00:00.000Z"],
])("proximaEntrega desde un martes a las 10: %s", (_caso, dia, entrega) => {
  expect(proximaEntrega(dia, 7, new Date("2026-09-15T10:00:00Z")).toISOString()).toBe(entrega);
});

const VERANO = "2026-09-15T10:00:00Z";
const INVIERNO = "2026-01-20T10:00:00Z";

// Con la zona fijada: en un runner en UTC, no convertir daría el mismo resultado.
describe("el horario en Madrid", () => {
  const zona = process.env.TZ;
  beforeEach(() => {
    process.env.TZ = "Europe/Madrid";
  });
  afterEach(() => {
    if (zona === undefined) delete process.env.TZ;
    else process.env.TZ = zona;
  });

  it.each([
    ["el lunes a la 1 en verano es el domingo a las 23 UTC", VERANO, 0, 1, 6, 23],
    ["el lunes a las 9 en invierno es el lunes a las 8 UTC", INVIERNO, 0, 9, 0, 8],
  ])("%s, y al revés", (_caso, iso, dia, hora, dia_semana, hora_utc) => {
    const desde = new Date(iso);
    expect(aHorarioUtc(dia, hora, desde)).toEqual({ dia_semana, hora_utc });
    expect(aHorarioLocal(dia_semana, hora_utc, desde)).toEqual({ dia, hora });
  });
});

// Vale en cualquier zona de desfase entero.
it.each([VERANO, INVIERNO])("el horario va y vuelve entre local y UTC sin moverse (%s)", (iso) => {
  const desde = new Date(iso);
  for (let dia = 0; dia < 7; dia += 1) {
    for (let hora = 0; hora < 24; hora += 1) {
      const utc = aHorarioUtc(dia, hora, desde);
      expect(aHorarioLocal(utc.dia_semana, utc.hora_utc, desde)).toEqual({ dia, hora });
      const local = aHorarioLocal(dia, hora, desde);
      expect(aHorarioUtc(local.dia, local.hora, desde)).toEqual({ dia_semana: dia, hora_utc: hora });
    }
  }
});
