/** Qué lleva nombre en la carta, de quién es y qué queda en puntos. */
import { describe, expect, it } from "vitest";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import type { LicitacionSummary, ScoredOpportunity } from "@/lib/api-types";
import {
  despachadasDe,
  diasDeCierres,
  diasDesde,
  diaTras,
  marcasDe,
  otrasDe,
  paraTiDe,
  tuyasDe,
  type AmbitoRadar,
} from "../cierres";
import { cierre, HOY } from "./cierre";

/** Las 20:00 de ese día en Madrid. */
const AHORA = Date.parse(`${HOY}T19:00:00Z`);

const ids = (cierres: readonly { id: string }[]) => cierres.map(({ id }) => id);

const enAgenda = (licitacion_id: string, due_date: string | null, cambios: Partial<PipelineAgendaItem> = {}) =>
  ({
    kind: "pursuit",
    licitacion_id,
    pursuit_id: 7,
    titulo: "Soporte de sistemas",
    organo: "Alcaldía del Ayuntamiento de Vigo",
    ccaa: "Galicia",
    // Sin base acreditada: lo que enseña el Resumen es lo publicado.
    importe_eur: null,
    importe_publicado: 120_000,
    status: "preparing",
    decision: "go",
    banda: "semana",
    due_date,
    ...cambios,
  }) as PipelineAgendaItem;

describe("lo tuyo", () => {
  it("es lo que aún admite oferta, por orden de cierre", () => {
    const tuyas = tuyasDe(
      [
        enAgenda("TARDE", "2027-01-05", { due_hora: "18:00" }),
        enAgenda("SIN-HORA", "2027-01-05"),
        enAgenda("PRONTO", "2027-01-05", { due_hora: "09:30" }),
        enAgenda("HOY", HOY, { due_hora: "14:00" }),
        enAgenda("AYER", "2026-12-30"),
        enAgenda("SIN-FECHA", null),
        enAgenda("PRESENTADA", "2027-01-05", { banda: "en_resolucion" }),
        // Vence hoy, pero a una hora que ya pasó.
        enAgenda("PASADA", HOY, { banda: "plazo_pasado" }),
        enAgenda("DESCARTADA", HOY, { decision: "no_go" }),
        enAgenda("TAREA", "2027-01-02", { kind: "tarea" }),
        enAgenda("CONTRATO", "2027-01-02", { kind: "contrato" }),
        // Su fecha es la de la ventana en la que se espera la siguiente licitación.
        enAgenda("RELICITACIÓN", "2027-01-02", { due_kind: "relicitacion" }),
      ],
      HOY,
    );
    expect(ids(tuyas)).toEqual(["HOY", "PRONTO", "TARDE", "SIN-HORA"]);
  });

  it("trae lo que enseñan el mapa y la ficha", () => {
    expect(tuyasDe([enAgenda("A/1", "2027-01-08", { due_hora: "14:00" })], HOY)).toEqual([
      cierre({ id: "A/1", hora: "14:00", href: "/oportunidades/7", fase: "preparing" }),
    ]);
  });

  it.each([
    ["go", false],
    ["pending", true],
    // Una API anterior no la manda: no se pide decidir algo que quizá ya esté decidido.
    [null, false],
  ] as const)("con la decisión en %j, por decidir es %j", (decision, porDecidir) => {
    expect(tuyasDe([enAgenda("A", HOY, { decision })], HOY)[0].porDecidir).toBe(porDecidir);
  });

  it("dos lotes de la misma licitación son una sola marca", () => {
    const lotes = [enAgenda("A", "2027-01-05", { pursuit_id: 1 }), enAgenda("A", "2027-01-05", { pursuit_id: 2 })];
    expect(tuyasDe(lotes, HOY).map(({ href }) => href)).toEqual(["/oportunidades/1"]);
  });

  it("lo ya presentado, vencido hoy o descartado se cuenta aparte mientras no pase su día", () => {
    const despachadas = despachadasDe(
      [
        enAgenda("PRESENTADA", "2027-01-05", { banda: "en_resolucion" }),
        enAgenda("PASADA", HOY, { banda: "plazo_pasado" }),
        enAgenda("DESCARTADA", HOY, { decision: "no_go" }),
        enAgenda("ANULADA", "2027-01-08", { banda: "plazo_pasado", expediente_cerrado: true }),
        enAgenda("AYER", "2026-12-30", { banda: "en_resolucion" }),
        enAgenda("SIN-FECHA", null, { banda: "en_resolucion" }),
        enAgenda("CONTRATO", HOY, { kind: "contrato", banda: "en_resolucion" }),
        enAgenda("PENDIENTE", HOY),
      ],
      HOY,
    );
    expect(despachadas).toEqual([
      { id: "PRESENTADA", dias: 5, cuenta: true },
      { id: "PASADA", dias: 0, cuenta: true },
      // Ni la que descartaste es ya tuya ni la anulada cierra ese día.
      { id: "DESCARTADA", dias: 0, cuenta: false },
      { id: "ANULADA", dias: 8, cuenta: false },
    ]);
  });
});

describe("lo recomendado", () => {
  const LIBRE: AmbitoRadar = {
    ccaas: [],
    importeMin: null,
    importeMax: null,
    publicadas: { desde: null, hasta: null },
    incomprobable: false,
  };
  const NADA = new Set<string>();
  const enRadar = (id_externo: string, cambios: Partial<ScoredOpportunity> = {}): ScoredOpportunity => ({
    id_externo,
    titulo: "ERP municipal",
    organo_contratacion: "Universidad de León",
    ccaa: "Castilla y León",
    importe: 50_000,
    fecha_limite: "2027-01-05T14:00:00+01:00",
    score: 81.6,
    band: "Caliente",
    ...cambios,
  });

  it("son las calientes del Radar en su orden, sin lo tuyo, lo que ya sigues ni lo que no está en plazo", () => {
    const radar = [
      enRadar("MÍA"),
      enRadar("SEGUIDA"),
      enRadar("B", { score: 90, fecha_limite: "2027-01-20" }),
      enRadar("PASADA", { fecha_limite: "2026-12-30" }),
      enRadar("SIN-PLAZO", { fecha_limite: null }),
      enRadar("C", { score: 80 }),
      enRadar("D", { score: 70 }),
      enRadar("E", { score: 60 }),
    ];
    const recomendadas = paraTiDe(radar, new Set(["MÍA"]), new Set(["SEGUIDA"]), HOY, LIBRE, AHORA);
    expect(ids(recomendadas)).toEqual(["B", "C", "D", "E"]);
  });

  it("si no hay tres calientes, las tres primeras aunque no lo sean", () => {
    const radar = ["A", "B", "C", "D"].map((id, i) => enRadar(id, { band: i === 0 ? "Caliente" : "Atractiva" }));
    expect(ids(paraTiDe(radar, NADA, NADA, HOY, LIBRE, AHORA))).toEqual(["A", "B", "C"]);
  });

  it("la de hoy se recomienda hasta su hora, y sin hora todo el día", () => {
    const radar = [
      enRadar("CERRÓ-A-LAS-14", { fecha_limite: `${HOY}T13:00:00Z` }),
      enRadar("CIERRA-A-LAS-21", { fecha_limite: `${HOY}T20:00:00Z` }),
      enRadar("SIN-HORA", { fecha_limite: HOY }),
    ];
    expect(ids(paraTiDe(radar, NADA, NADA, HOY, LIBRE, AHORA))).toEqual(["CIERRA-A-LAS-21", "SIN-HORA"]);
  });

  it("lleva su puntuación, la hora de Madrid y el enlace a su fila", () => {
    const radar = [enRadar("2026/1", { fecha_limite: "2027-01-06T13:30:00Z" })];
    const [recomendada] = paraTiDe(radar, NADA, NADA, HOY, LIBRE, AHORA);
    expect(recomendada).toEqual({
      id: "2026/1",
      clase: "parati",
      dias: 6,
      dia: "2027-01-06",
      hora: "14:30",
      titulo: "ERP municipal",
      organo: "Universidad de León",
      corto: "Universidad de León",
      ccaa: "Castilla y León",
      importe: 50_000,
      href: "/radar?fila=2026%2F1",
      score: 81.6,
      banda: "Caliente",
    });
  });

  it("cierra el día en el que la cuentan los puntos; si aquí esa hora ya es del siguiente, no se dice", () => {
    const radar = [enRadar("A", { fecha_limite: "2027-01-05T23:59:00+00:00" })];
    expect(paraTiDe(radar, NADA, NADA, HOY, LIBRE, AHORA)[0]).toMatchObject({ dias: 5, dia: "2027-01-05", hora: null });
  });

  it("no enseña nada si hay un filtro que el Radar no permite comprobar", () => {
    expect(paraTiDe([enRadar("A")], NADA, NADA, HOY, { ...LIBRE, incomprobable: true }, AHORA)).toEqual([]);
  });

  it.each([
    ["la comunidad", { ccaas: ["Galicia", "Madrid"] }, ["BARATA", "CARA"]],
    ["el importe mínimo", { importeMin: 50_000 }, ["CARA", "OTRA"]],
    ["el importe máximo", { importeMax: 50_000 }, ["BARATA", "OTRA"]],
    ["los dos importes", { importeMin: 20_000, importeMax: 60_000 }, ["OTRA"]],
    ["desde qué día se publicó", { publicadas: { desde: "2026-12-20", hasta: null } }, ["CARA", "OTRA"]],
    ["hasta qué día se publicó", { publicadas: { desde: null, hasta: "2026-12-20" } }, ["BARATA", "CARA"]],
  ])("comprueba %s del ámbito, y lo que no trae el dato se queda fuera", (_filtro, ambito, esperadas) => {
    const radar = [
      enRadar("BARATA", { ccaa: "Madrid", importe: 10_000, fecha_publicacion: "2026-12-01" }),
      enRadar("CARA", { ccaa: "Galicia", importe: 900_000, fecha_publicacion: "2026-12-20T09:00:00+00:00" }),
      enRadar("OTRA", { fecha_publicacion: "2026-12-30" }),
      enRadar("SIN-DATOS", { ccaa: null, importe: null }),
    ];
    // Lo que no trae el dato entra si nadie filtra por él.
    const conPlaza = radar.toReversed();
    expect(ids(paraTiDe(conPlaza, NADA, NADA, HOY, LIBRE, AHORA))).toContain("SIN-DATOS");
    expect(ids(paraTiDe(radar, NADA, NADA, HOY, { ...LIBRE, ...ambito }, AHORA))).toEqual(esperadas);
  });
});

describe("el resto con nombre", () => {
  const licitacion = (id_externo: string, cambios: Partial<LicitacionSummary> = {}): LicitacionSummary => ({
    id_externo,
    titulo: "Limpieza",
    fecha_limite: "2027-01-05",
    ...cambios,
  });

  it("no repite lo del equipo ni lo recomendado, ni enseña lo que no está en plazo", () => {
    const lista = [
      licitacion("A"),
      licitacion("DEL-EQUIPO"),
      licitacion("B/2", { organo_contratacion: "ENAIRE", importe: 0, fecha_publicacion: "2026-12-20" }),
      licitacion("PASADA", { fecha_limite: "2026-12-01" }),
      licitacion("CERRÓ-A-LAS-14", { fecha_limite: `${HOY}T13:00:00Z` }),
    ];
    expect(otrasDe(lista, new Set(["DEL-EQUIPO"]), [cierre({ id: "A" })], HOY, AHORA)).toEqual([
      expect.objectContaining({
        id: "B/2",
        clase: "otra",
        dias: 5,
        hora: null,
        corto: "ENAIRE",
        // La fuente manda un cero cuando no lo publica.
        importe: null,
        href: "/detalle?lic=B%2F2",
        publicada: "2026-12-20",
      }),
    ]);
  });

  it("sin órgano ni título publicados lo dice, y el expediente hace de título", () => {
    expect(otrasDe([licitacion("EXP-9", { titulo: " " })], new Set(), [], HOY)[0]).toMatchObject({
      titulo: "EXP-9",
      organo: "Órgano sin publicar",
      importe: null,
    });
  });
});

describe("las marcas y los días", () => {
  it("lo tuyo elige sitio primero, con un tope, y detrás lo recomendado y el resto", () => {
    const tuyas = Array.from({ length: 11 }, (_, i) => cierre({ id: `T${i}` }));
    const marcas = marcasDe(tuyas, [cierre({ id: "P" })], [cierre({ id: "O" })]);
    expect(ids(marcas)).toEqual(["T0", "T1", "T2", "T3", "T4", "T5", "T6", "T7", "P", "O"]);
  });

  it("de lo recomendado llevan nombre las tres primeras, y todas si hay pocas en plazo", () => {
    const paraTi = ["A", "B", "C", "D", "E"].map((id) => cierre({ id, clase: "parati" }));
    const sinNombre = (pocas: boolean) => ids(marcasDe([], paraTi, [], pocas).filter((m) => m.sinNombre));
    expect(sinNombre(false)).toEqual(["D", "E"]);
    expect(sinNombre(true)).toEqual([]);
  });

  it("los días van en cuenta desde hoy, sin los que no tienen cierres", () => {
    const dias = [
      { fecha: HOY, count: 3 },
      { fecha: "2027-01-01", count: 0 },
      { fecha: "2027-01-04", count: 5 },
    ];
    expect(diasDeCierres(dias, HOY)).toEqual([
      { dia: 0, fecha: HOY, count: 3 },
      { dia: 4, fecha: "2027-01-04", count: 5 },
    ]);
  });
});

describe("la cuenta de días", () => {
  it.each([
    ["el mismo día", HOY, HOY, 0],
    ["al cambiar de año", HOY, "2027-01-05", 5],
    ["por un 29 de febrero", "2028-02-28", "2028-03-01", 2],
    // El 28 de marzo dura 23 horas y el 31 de octubre, 25.
    ["al adelantar la hora en marzo", "2027-03-27", "2027-03-29", 2],
    ["al atrasarla en octubre", "2027-10-30", "2027-11-01", 2],
    ["desde el propio día del cambio", "2027-10-31", "2027-11-30", 30],
  ])("es de calendario, de ida y de vuelta: %s", (_caso, hoy, fecha, dias) => {
    expect(diasDesde(hoy, fecha)).toBe(dias);
    expect(diaTras(hoy, dias)).toBe(fecha);
  });
});
