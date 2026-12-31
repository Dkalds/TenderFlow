/** Lo que dicen las tiras y las fichas del abanico, con el reloj en Madrid. */
import { describe, expect, it } from "vitest";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import type { Tira } from "../abanico-tiras";
import {
  claseDe,
  cuandoDe,
  detalleDe,
  finDeContrato,
  marcaDe,
  nombreDeTira,
  resumenDeTira,
  rotuloDe,
  ventanaDe,
} from "../abanico-texto";

/** En UTC aún es 31 de diciembre; en Madrid ya es 1 de enero, y `dias_restantes` cuenta desde ahí. */
const AHORA = new Date("2026-12-31T23:30:00Z");

function item(datos: Partial<PipelineAgendaItem> = {}): PipelineAgendaItem {
  return {
    kind: "pursuit",
    urgencia: "semana",
    banda: "semana",
    due_kind: "plazo",
    dias_restantes: 4,
    due_date: "2027-01-05",
    licitacion_id: "EXP-1",
    pursuit_id: 1,
    titulo: "El objeto del contrato es la contratación de un SOC provincial",
    organo: "Diputación de Teruel",
    status: "preparing",
    cuenta_en: [],
    ...datos,
  } as PipelineAgendaItem;
}

const OFERTA_ECONOMICA = item({ kind: "tarea", due_kind: "accion", tarea_id: 1, tarea_texto: "Oferta económica" });
const SIN_DECIDIR = item({ status: "identified", cuenta_en: ["go_no_go", "sin_paso"] });
const ANTICIPADA = item({
  due_kind: "relicitacion",
  banda: "mes",
  dias_restantes: -10,
  expediente_cerrado: true,
  adjudicatario: "Indra",
  fecha_fin_efectiva: "2027-06-30",
});
const CONTRATO = item({
  kind: "contrato",
  due_kind: "relicitacion",
  fecha_fin_efectiva: "2027-02-12",
  fecha_fin_origen: "duracion",
});
const HITO = item({
  kind: "hito",
  due_kind: "hito_pliego",
  hito: { nombre: "Visita", origen_fecha: "calculada", explicacion: "Calculada: 6 días antes del cierre" } as never,
});

function tira(clave: Tira["clave"], items: PipelineAgendaItem[] = []): Tira {
  const dia = clave === "hoy" ? 0 : clave.startsWith("dia-") ? Number(clave.slice(4)) : null;
  return { clave, dia, compromisos: items.map((uno) => ({ item: uno, cuelgan: [] })), segundo: [] };
}

describe("nombreDeTira", () => {
  it.each([
    ["hoy", "hoy", 1, "Hoy, viernes 1 de enero", ["viernes", "enero", "Hoy"]],
    ["dia-1", "sáb", 2, "Sábado 2 de enero", ["sábado", "enero", "Mañana"]],
    ["dia-4", "mar", 5, "Martes 5 de enero", ["martes", "enero", "En 4 días"]],
    ["quincena", "17–31 ene", null, "Del 17 al 31 de enero", []],
    ["atrasado", "atrasado", null, "Atrasado", []],
    ["despues", "más adelante", null, "Más adelante", []],
    ["sin_fecha", "sin fecha", null, "Sin fecha", []],
  ] as const)("%s", (clave, corto, numero, largo, junto) => {
    expect(nombreDeTira(tira(clave), AHORA)).toEqual({ corto, numero, largo, junto });
  });

  it("el tramo que cambia de mes dice los dos", () => {
    expect(nombreDeTira(tira("quincena"), new Date("2027-01-10T12:00:00Z"))).toMatchObject({
      corto: "26 ene – 9 feb",
      largo: "Del 26 de enero al 9 de febrero",
    });
  });
});

describe("resumenDeTira", () => {
  it("dice el día y cuánto falta", () => {
    expect(resumenDeTira(tira("hoy"), AHORA, null)).toBe("Hoy, viernes 1 de enero");
    expect(resumenDeTira(tira("dia-4", [OFERTA_ECONOMICA]), AHORA, null)).toBe("Martes 5 de enero, en 4 días");
    expect(resumenDeTira(tira("atrasado", [OFERTA_ECONOMICA]), AHORA, null)).toBe("Atrasado");
  });

  it("con un contador puesto dice cuántos cuentan", () => {
    expect(resumenDeTira(tira("dia-1", [SIN_DECIDIR, OFERTA_ECONOMICA]), AHORA, "go_no_go")).toBe(
      "Sábado 2 de enero, mañana: 1 de 2 por decidir",
    );
  });
});

describe("la marca y el rótulo", () => {
  it.each([
    ["una oferta", item(), "oferta", "Diputación de Teruel"],
    ["una oferta sin órgano", item({ organo: null }), "oferta", "SOC provincial"],
    ["una sin decidir", SIN_DECIDIR, "sin_decidir", "Diputación de Teruel"],
    ["una presentada", item({ banda: "en_resolucion" }), "presentada", "Diputación de Teruel"],
    ["una tarea", OFERTA_ECONOMICA, "tarea", "Oferta económica"],
    ["un plazo del pliego", HITO, "tarea", "Visita"],
    ["una anticipada sin decidir", { ...ANTICIPADA, decision: "pending" }, "renovar", "Diputación de Teruel"],
    ["un contrato", CONTRATO, "renovar", "Diputación de Teruel"],
  ] as [string, PipelineAgendaItem, string, string][])("%s", (_caso, uno, marca, rotulo) => {
    expect([marcaDe(uno), rotuloDe(uno)]).toEqual([marca, rotulo]);
  });
});

it.each([
  ["oferta", item()],
  ["sin decidir", SIN_DECIDIR],
  ["tarea", OFERTA_ECONOMICA],
  ["plazo del pliego", HITO],
  ["renovación anticipada", ANTICIPADA],
])("la clase, en palabras: %s", (clase, uno) => {
  expect(claseDe(uno)).toBe(clase);
});

describe("cuandoDe", () => {
  it.each([
    ["en su día, solo la hora", item({ due_hora: "14:00" }), "dia-4", "hasta las 14:00"],
    ["en su día, sin hora, nada", item(), "dia-4", null],
    ["atrasado", item({ dias_restantes: -3 }), "atrasado", "hace 3 días"],
    ["atrasado de hoy", item({ dias_restantes: 0, banda: "vencida" }), "atrasado", "venció hoy"],
    ["del 16 al 30", item({ dias_restantes: 19, due_date: "2027-01-20" }), "quincena", "mié 20 ene"],
    ["más adelante", item({ dias_restantes: 90, due_date: "2027-04-01" }), "despues", "1 abr 2027"],
    ["presentada", item({ dias_restantes: -3, banda: "en_resolucion" }), "sin_fecha", null],
    ["sin fecha", item({ dias_restantes: null, due_date: null }), "sin_fecha", null],
    // Suelto parecería el plazo de presentación, y es cuándo se espera el nuevo concurso.
    [
      "una renovación que aún no toca",
      { ...ANTICIPADA, dias_restantes: 90, due_date: "2027-04-01" },
      "despues",
      "ventana desde el 1 abr 2027",
    ],
  ] as [string, PipelineAgendaItem, Tira["clave"], string | null][])("%s", (_caso, uno, clave, texto) => {
    expect(cuandoDe(uno, tira(clave))).toBe(texto);
  });
});

it.each([
  ["abierta hace días", { dias_restantes: -60 }, "ventana abierta hace 60 días"],
  ["se abre hoy", { dias_restantes: 0 }, "ventana abierta hoy"],
  ["aún cerrada", { dias_restantes: 20, due_date: "2027-01-20" }, "ventana desde el mié 20 ene"],
  ["ya con la renovación preparada", { due_kind: "fin_contrato", dias_restantes: 20 }, null],
] as [string, Partial<PipelineAgendaItem>, string | null][])("la ventana de un contrato: %s", (_caso, datos, texto) => {
  expect(ventanaDe({ ...CONTRATO, ...datos })).toBe(texto);
});

describe("detalleDe", () => {
  it.each([
    ["una oferta", item({ responsible_name: "Ana" }), ["Diputación de Teruel", "Ana"]],
    [
      "una que ganó otro",
      item({ expediente_cerrado: true, adjudicatario: "Indra" }),
      ["Adjudicada a Indra", "Diputación de Teruel"],
    ],
    ["una anticipada", ANTICIPADA, ["Lo tiene Indra", "acaba el 30 de junio", "Diputación de Teruel"]],
    ["una tarea", OFERTA_ECONOMICA, ["SOC provincial", "Diputación de Teruel"]],
    ["un plazo calculado", HITO, ["SOC provincial", "Calculada: 6 días antes del cierre"]],
    ["un contrato", CONTRATO, ["acaba el 12 de febrero", "fecha estimada por duración", "Diputación de Teruel"]],
  ] as [string, PipelineAgendaItem, string[]][])("%s", (_caso, uno, partes) => {
    expect(detalleDe(uno, AHORA)).toEqual(partes);
  });
});

it.each([
  ["2027-02-12", "acaba el 12 de febrero"],
  // El mes que viene, aunque ya sea otro año, no se confunde con ninguno.
  ["2026-12-15", "acabó el 15 de diciembre"],
  ["2027-12-20", "acaba el 20 de diciembre de 2027"],
  ["2025-12-20", "acabó el 20 de diciembre de 2025"],
  ["2029-02-12", "acaba el 12 de febrero de 2029"],
  [null, null],
])("el fin de contrato %s", (fin, texto) => {
  expect(finDeContrato(item({ fecha_fin_efectiva: fin }), AHORA)).toBe(texto);
});
