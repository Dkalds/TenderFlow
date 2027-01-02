/** Dónde cae cada compromiso en la agenda por días. */
import { describe, expect, it } from "vitest";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { type Bloque, bloquesDe, claseDeFila, contadorDeEnlace, pasa, repartir } from "../reparto";

let id = 0;
function item(dias: number | null, datos: Partial<PipelineAgendaItem> = {}): PipelineAgendaItem {
  id += 1;
  return {
    kind: "pursuit",
    due_kind: "plazo",
    banda: "semana",
    dias_restantes: dias,
    licitacion_id: `EXP-${id}`,
    pursuit_id: id,
    cuenta_en: [],
    ...datos,
  } as PipelineAgendaItem;
}

const resumen = (bloques: Bloque[]) =>
  bloques.map((bloque) =>
    bloque.tipo === "hueco"
      ? `nada ${bloque.desde}-${bloque.hasta}`
      : `${bloque.tipo === "dia" ? bloque.dia : bloque.tipo}:${bloque.filas.length}`,
  );

describe("claseDeFila", () => {
  it.each([
    ["presentar", item(3)],
    ["decidir", item(3, { cuenta_en: ["go_no_go"] })],
    ["tarea", item(3, { kind: "tarea" })],
    ["plazo", item(3, { kind: "hito" })],
    ["responder", item(0, { banda: "plazo_pasado" })],
    ["esperar", item(null, { banda: "en_resolucion" })],
    ["renovar", item(-10, { kind: "contrato", due_kind: "relicitacion" })],
    ["renovar", item(-10, { due_kind: "relicitacion", cuenta_en: ["go_no_go"] })],
  ] as const)("%s", (clase, uno) => {
    expect(claseDeFila(uno)).toBe(clase);
  });
});

describe("bloquesDe", () => {
  it("va de lo atrasado a lo que no tiene fecha, con los huecos dichos y las fechas sueltas tras los 14 días", () => {
    const filas = [
      item(40),
      item(2),
      item(null, { kind: "tarea" }),
      item(-3, { kind: "tarea", banda: "vencida" }),
      item(0, { banda: "plazo_pasado" }),
      item(20),
      item(13),
    ];
    expect(resumen(bloquesDe(filas, { conHuecos: true }))).toEqual([
      "atrasado:1",
      "0:0",
      "responder:1",
      "nada 1-1",
      "2:1",
      "nada 3-12",
      "13:1",
      "20:1",
      "40:1",
      "sin_fecha:1",
    ]);
  });

  it("con un filtro no cuenta los días vacíos: lo estarían solo para él", () => {
    expect(resumen(bloquesDe([item(2), item(9)], { conHuecos: false }))).toEqual(["2:1", "9:1"]);
  });

  it("el plazo sin fecha del pliego va justo detrás de su oferta; sin ella, al final", () => {
    const oferta = item(4);
    const suyo = item(null, { kind: "hito", pursuit_id: oferta.pursuit_id });
    const suelto = item(null, { kind: "hito" });
    const bloques = bloquesDe([suelto, suyo, item(4), oferta], { conHuecos: false });
    expect(resumen(bloques)).toEqual(["4:3", "sin_fecha:1"]);
    const [dia] = bloques;
    const filas = dia.tipo === "hueco" ? [] : dia.filas;
    expect(filas.indexOf(suyo)).toBe(filas.indexOf(oferta) + 1);
  });

  it("dentro del día, primero lo que tiene hora", () => {
    const [sin, tarde, pronto] = [item(1), item(1, { due_hora: "14:00" }), item(1, { due_hora: "09:00" })];
    const [dia] = bloquesDe([sin, tarde, pronto], { conHuecos: false });
    expect(dia.tipo === "dia" && dia.filas).toEqual([pronto, tarde, sin]);
  });

  it("no pierde ni repite ninguna fila", () => {
    const filas = [null, -1, 0, 1, 13, 14, 15, 400].flatMap((dias) => [item(dias), item(dias, { kind: "hito" })]);
    const puestas = bloquesDe(filas, { conHuecos: true }).flatMap((bloque) =>
      bloque.tipo === "hueco" ? [] : bloque.filas,
    );
    expect(puestas).toHaveLength(filas.length);
    expect(new Set(puestas)).toEqual(new Set(filas));
  });
});

describe("repartir y filtrar", () => {
  const TODOS = [
    item(3),
    item(4, { cuenta_en: ["go_no_go"] }),
    item(4, { kind: "tarea" }),
    item(0, { banda: "plazo_pasado" }),
    item(null, { banda: "en_resolucion" }),
    item(null, { kind: "contrato", due_kind: "fin_contrato", due_date: null }),
    item(-5, { kind: "contrato", due_kind: "relicitacion", due_date: "2027-03-01" }),
  ];

  it("saca de los días lo presentado y lo que se renueva", () => {
    const { principal, presentadas, renovar } = repartir(TODOS);
    expect([principal.length, presentadas.length, renovar.length]).toEqual([4, 1, 2]);
  });

  it("de lo que se renueva, primero lo ya publicado, luego lo que antes toca y al final lo que no tiene día", () => {
    const contrato = (due_date: string | null, datos: Partial<PipelineAgendaItem> = {}) =>
      item(null, { kind: "contrato", due_kind: "relicitacion", due_date, ...datos });
    const acabado = contrato(null, { fecha_fin_efectiva: "2026-10-01" });
    const despues = contrato("2027-06-01", { fecha_fin_efectiva: "2027-02-12" });
    const antes = contrato("2027-01-10", { fecha_fin_efectiva: "2028-02-12" });
    const publicado = contrato("2027-02-20", { due_kind: "plazo", relicitacion_limite: "2027-02-20" });
    expect(repartir([acabado, despues, antes, publicado]).renovar).toEqual([publicado, antes, despues, acabado]);
  });

  it("los tres filtros cubren la lista entera sin repetir", () => {
    const { principal } = repartir(TODOS);
    const cuantos = (["go_no_go", "presentar", "tareas"] as const).map(
      (filtro) => principal.filter((uno) => pasa(uno, filtro)).length,
    );
    expect(cuantos).toEqual([1, 1, 2]);
  });

  it("solo el contador que no es uno de los filtros sale como el de un enlace", () => {
    expect(contadorDeEnlace("sin_paso")?.key).toBe("sin_paso");
    expect(contadorDeEnlace("go_no_go")).toBeNull();
    expect(contadorDeEnlace(null)).toBeNull();
  });
});
