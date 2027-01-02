import { describe, expect, it } from "vitest";
import { columnasDe, fraseDeOferta, perfilDeDias, rotuloDe, type DocumentoOferta } from "../_lib/dias-oferta";
import { HILO } from "../_lib/rio-ficha";

/** Jueves, a mediodía en Madrid. */
const AHORA = Date.parse("2026-12-31T11:00:00Z");
const documento = (nombre: string, vence: string | null, listo = false): DocumentoOferta => ({
  clave: nombre,
  nombre,
  listo,
  vence,
});
const columnas = (cierre: string | null, documentos: DocumentoOferta[] = []) =>
  columnasDe({ cierre, documentos, ahora: AHORA });
const nombres = (columna: { documentos: DocumentoOferta[] }) => columna.documentos.map(({ nombre }) => nombre);

describe("los días que quedan", () => {
  it("a ocho días hay una columna por día, y el fin de semana no es de trabajo", () => {
    const dias = columnas("2027-01-08T23:59:00+01:00");
    expect(dias).toHaveLength(9);
    expect(dias.map(({ laborables }) => laborables)).toEqual([1, 1, 0, 0, 1, 1, 1, 1, 1]);
    expect(rotuloDe(dias[0], true)).toEqual({ titulo: "Hoy", detalle: "jueves" });
    expect(rotuloDe(dias[8], false)).toEqual({ titulo: "8\u00a0ene", detalle: "viernes" });
  });

  it("si cierra hoy solo queda hoy", () => {
    expect(columnas("2026-12-31T23:59:00+01:00")).toHaveLength(1);
  });

  it("a cuarenta días agrupa los de en medio sin perder ninguno, y hoy y el cierre van solos", () => {
    const dias = columnas("2027-02-09");
    expect(dias).toHaveLength(9);
    expect(dias.reduce((suma, { dias: n }) => suma + n, 0)).toBe(41);
    expect([dias[0].dias, dias[8].dias]).toEqual([1, 1]);
    expect(dias[8].desde).toBe("2027-02-09");
    expect(rotuloDe(dias[1], false)).toEqual({ titulo: "1 a 6\u00a0ene", detalle: "4 de trabajo" });
    // El 25 de enero cae a mitad de una columna.
    const enMedio = columnas("2027-02-09", [documento("DEUC", "2027-01-25")]);
    expect(enMedio.filter((columna) => columna.documentos.length > 0)).toHaveLength(1);
  });

  it("vencido a mitad del día, vencido hace días o sin plazo publicado, no reparte nada", () => {
    expect(columnas("2026-12-31T09:00:00+01:00")).toEqual([]);
    expect(columnas("2026-12-20", [documento("DEUC", "2026-12-31")])).toEqual([]);
    expect(columnas(null, [documento("DEUC", "2026-12-31")])).toEqual([]);
  });

  it("lo vencido se hace hoy, lo que se pasa del cierre cae en él y lo que no tiene fecha no se la inventa", () => {
    const dias = columnas("2027-01-04", [
      documento("Atrasado", "2026-12-20"),
      documento("Hecho hace días", "2026-12-20", true),
      documento("Hecho para el lunes", "2027-01-04", true),
      documento("Tarde", "2027-02-01"),
      documento("Sin fecha", null),
    ]);
    expect(nombres(dias[0])).toEqual(["Atrasado"]);
    expect(nombres(dias[4])).toEqual(["Hecho para el lunes", "Tarde"]);
    expect(dias.flatMap(nombres)).not.toContain("Sin fecha");
  });
});

it("el río se abre en día de trabajo, se queda en un hilo el fin de semana y sin días es un hilo entero", () => {
  const dias = columnas("2027-01-08");
  const perfil = perfilDeDias(dias);
  const en = (columna: number) => perfil[Math.round((24 + (columna + 0.5) * (1300 / 9) + 12) / 6)];
  expect(en(0)).toBeCloseTo(36);
  expect(en(2)).toBeCloseTo(HILO);
  expect(new Set(perfilDeDias([]))).toEqual(new Set([HILO]));
});

describe("la frase", () => {
  const kit = (listos: number, total = 7, estado_ficha = "extraida") => ({ listos, total, estado_ficha });
  const frase = (status: string, tender_deadline: string | null, k?: ReturnType<typeof kit>, mas: object = {}) => {
    const pursuit = { status, tender_deadline, submitted_at: null, adjudicacion: null, ...mas };
    const { primera, segunda } = fraseDeOferta(pursuit as never, k, columnas(tender_deadline), AHORA);
    return `${primera} ${segunda}`;
  };

  it.each([
    ["Faltan 5 documentos. Quedan 7 días de trabajo.", "2027-01-08", kit(2)],
    // El 1 de enero cuenta: los festivos no se descuentan.
    ["Falta 1 documento. Quedan 2 días de trabajo.", "2027-01-02", kit(6)],
    ["Faltan 5 documentos. Cierra hoy, a las 23:59.", "2026-12-31T23:59:00+01:00", kit(2)],
    ["Faltan 5 documentos. El plazo ya pasó.", "2026-12-20", kit(2)],
    ["Faltan 5 documentos. El anuncio no trae plazo.", null, kit(2)],
    ["Todo listo. Falta presentarla.", "2027-01-08", kit(7)],
    ["Todo listo. El plazo ya pasó.", "2026-12-20", kit(7)],
    ["Falta leer el pliego. Quedan 7 días de trabajo.", "2027-01-08", kit(0, 0, "sin_ficha")],
    ["El pliego no da la lista. Quedan 7 días de trabajo.", "2027-01-08", kit(0, 0)],
    ["Lo que hay que presentar. Quedan 7 días de trabajo.", "2027-01-08", undefined],
  ])("%s", (esperada, plazo, k) => {
    expect(frase("preparing", plazo, k)).toBe(esperada);
  });

  it("en un sistema dinámico vivo no echa en falta el plazo, y si aún corre lo cuenta", () => {
    const sda = { admite_empresas: true };
    expect(frase("preparing", null, kit(2), sda)).toBe(
      "Faltan 5 documentos. Se puede entrar mientras dure el sistema.",
    );
    expect(frase("preparing", "2027-01-08", kit(2), sda)).toBe("Faltan 5 documentos. Quedan 7 días de trabajo.");
  });

  it("en sábado, dice si queda un día de trabajo o ninguno", () => {
    const sabado = Date.parse("2027-01-02T11:00:00Z");
    const segunda = (tender_deadline: string) =>
      fraseDeOferta(
        { status: "preparing", tender_deadline } as never,
        kit(6),
        columnasDe({ cierre: tender_deadline, documentos: [], ahora: sabado }),
        sabado,
      ).segunda;
    expect(segunda("2027-01-04")).toBe("Queda 1 día de trabajo.");
    expect(segunda("2027-01-03")).toBe("Solo queda el fin de semana.");
  });

  it("entregada o cerrada, ya no cuenta días ni documentos", () => {
    expect(frase("submitted", "2026-12-20", kit(6))).toBe("Ya está presentada. Ahora decide el órgano.");
    expect(frase("won", "2026-12-20", kit(6))).toBe("Ya está presentada. Se ganó.");
    expect(frase("withdrawn", "2026-12-20", kit(6))).toBe("No se presentó. Se retiró antes.");
    expect(frase("withdrawn", "2026-12-20", kit(6), { submitted_at: "2026-12-19T10:00:00Z" })).toBe(
      "Ya está presentada. Se retiró después.",
    );
  });
});
