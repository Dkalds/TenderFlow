/**
 * El reparto de la agenda en tiras y cinta. Lo que más importa es que nada se
 * pierda: un compromiso sin tira no da error, simplemente no se ve.
 */
import { describe, expect, it } from "vitest";
import type { AgendaKind, PipelineAgendaItem } from "@/hooks/use-pursuits";
import { type AgendaBanda, aunNoPideNada, BANDAS } from "../../agenda/agenda-meta";
import { type Compromiso, cuantos, cuentaEn, deLaTira, repartir, tiraDeEntrada } from "../abanico-tiras";

let siguiente = 0;

function item(datos: Partial<PipelineAgendaItem> = {}): PipelineAgendaItem {
  siguiente += 1;
  return {
    kind: "pursuit",
    urgencia: "semana",
    banda: datos.urgencia ?? "semana",
    due_kind: "plazo",
    dias_restantes: 5,
    licitacion_id: `EXP-${siguiente}`,
    pursuit_id: siguiente,
    titulo: `Expediente ${siguiente}`,
    cuenta_en: [],
    ...datos,
  } as PipelineAgendaItem;
}

/** A `dias` vista, con el tramo que le pondría la API. */
function aDias(dias: number, datos: Partial<PipelineAgendaItem> = {}): PipelineAgendaItem {
  const banda: AgendaBanda =
    dias < 0 ? "vencida" : dias === 0 ? "hoy" : dias <= 7 ? "semana" : dias <= 30 ? "mes" : "despues";
  return item({ dias_restantes: dias, banda, ...datos });
}

const tarea = (dias: number | null, datos: Partial<PipelineAgendaItem> = {}) =>
  dias == null
    ? item({
        kind: "tarea",
        due_kind: "accion",
        dias_restantes: null,
        banda: "sin_fecha",
        tarea_id: ++siguiente,
        ...datos,
      })
    : aDias(dias, { kind: "tarea", due_kind: "accion", tarea_id: ++siguiente, ...datos });

const hitoSinFecha = (pursuit: PipelineAgendaItem) =>
  item({
    kind: "hito",
    due_kind: "hito_pliego",
    dias_restantes: null,
    banda: pursuit.banda,
    pursuit_id: pursuit.pursuit_id,
    hito: { clave: `h-${++siguiente}`, nombre: "Visita" } as PipelineAgendaItem["hito"],
  });

const contrato = (dias: number | null, datos: Partial<PipelineAgendaItem> = {}) =>
  dias == null
    ? item({ kind: "contrato", due_kind: "fin_contrato", dias_restantes: null, banda: "sin_fecha", ...datos })
    : aDias(dias, { kind: "contrato", due_kind: "relicitacion", fecha_fin_efectiva: "2027-06-30", ...datos });

const anticipada = (dias: number, datos: Partial<PipelineAgendaItem> = {}) =>
  aDias(dias, { due_kind: "relicitacion", ...(dias < 0 && { banda: "mes" }), ...datos });

const claves = (compromisos: readonly Compromiso[]) => compromisos.map(({ item: { licitacion_id } }) => licitacion_id);

/** Dónde ha caído un item: la clave de su tira, con el bloque, o la cinta. */
function dondeEsta(items: PipelineAgendaItem[], buscado: PipelineAgendaItem): string[] {
  const { tiras, cinta } = repartir(items);
  const tiene = (c: Compromiso) => c.item === buscado || c.cuelgan.includes(buscado);
  return [
    ...tiras.flatMap((tira) => [
      ...tira.compromisos.filter(tiene).map(() => tira.clave as string),
      ...tira.segundo.filter(tiene).map(() => `${tira.clave}/segundo`),
    ]),
    ...cinta.filter(tiene).map(() => "cinta"),
  ];
}

describe("nada se queda fuera", () => {
  const CLASES: AgendaKind[] = ["pursuit", "hito", "tarea", "contrato", "senal", "renovacion"];
  const DIAS: Record<AgendaBanda, (number | null)[]> = {
    vencida: [-40, -1, 0],
    hoy: [0],
    semana: [1, 7],
    plazo_pasado: [-12, null],
    mes: [8, 15, 16, 30, -20],
    despues: [31, 900],
    en_resolucion: [-3, 4, null],
    sin_fecha: [null],
  };
  const casos = CLASES.flatMap((kind) =>
    BANDAS.flatMap(({ key }) =>
      DIAS[key].flatMap((dias) =>
        (["plazo", "relicitacion"] as const).map((due_kind) => ({ kind, banda: key, dias, due_kind })),
      ),
    ),
  );

  it.each(casos)("$kind en $banda a $dias días ($due_kind) sale una sola vez", ({ kind, banda, dias, due_kind }) => {
    const compromiso = item({ kind, banda, dias_restantes: dias, due_kind });
    if (aunNoPideNada(compromiso)) return;
    expect(dondeEsta([compromiso], compromiso)).toHaveLength(1);
  });

  it("sin nada quedan Hoy, los quince días y del 16 al 30, vacíos", () => {
    const { tiras, cinta } = repartir([]);
    expect(tiras.map(({ clave }) => clave)).toEqual([
      "hoy",
      ...Array.from({ length: 15 }, (_, indice) => `dia-${indice + 1}`),
      "quincena",
    ]);
    expect(tiras.flatMap(deLaTira)).toEqual([]);
    expect(cinta).toEqual([]);
  });

  it("las tres tiras que solo salen con algo van en su sitio", () => {
    const { tiras } = repartir([tarea(-2), aDias(60), item({ banda: "sin_fecha", dias_restantes: null })]);
    expect(tiras[0].clave).toBe("atrasado");
    expect(tiras.slice(-3).map(({ clave }) => clave)).toEqual(["quincena", "despues", "sin_fecha"]);
  });

  it("doce cosas el mismo día van en su tira, en el orden de la API", () => {
    const doce = Array.from({ length: 12 }, () => aDias(9));
    const { tiras } = repartir(doce);
    const tira = tiras.find(({ clave }) => clave === "dia-9")!;
    expect(claves(tira.compromisos)).toEqual(claves(doce.map((uno) => ({ item: uno, cuelgan: [] }))));
    expect(cuantos(deLaTira(tira))).toBe(12);
  });
});

describe("lo que cuelga de una oferta", () => {
  it("la tarea del mismo día va dentro de su oferta; la de otro, a su día", () => {
    const oferta = aDias(5);
    const mismoDia = tarea(5, { pursuit_id: oferta.pursuit_id });
    const antes = tarea(2, { pursuit_id: oferta.pursuit_id });
    const { tiras } = repartir([antes, oferta, mismoDia]);
    expect(tiras.find(({ clave }) => clave === "dia-5")!.compromisos).toEqual([{ item: oferta, cuelgan: [mismoDia] }]);
    expect(tiras.find(({ clave }) => clave === "dia-2")!.compromisos).toEqual([{ item: antes, cuelgan: [] }]);
  });

  it.each([
    ["a cinco días", () => aDias(5), "dia-5"],
    ["del 16 al 30", () => aDias(20), "quincena"],
    ["presentada", () => aDias(-3, { banda: "en_resolucion" }), "sin_fecha/segundo"],
    ["anticipada", () => anticipada(-10), "cinta"],
  ])("un plazo del pliego sin fecha va con su oferta %s", (_caso, crear, donde) => {
    const oferta = crear();
    const hito = hitoSinFecha(oferta);
    expect(dondeEsta([oferta, hito], hito)).toEqual([donde]);
    expect(dondeEsta([oferta, hito], oferta)).toEqual([donde]);
  });

  it("sin su oferta delante, el plazo sin fecha va a «Sin fecha»", () => {
    const hito = hitoSinFecha(aDias(5));
    expect(dondeEsta([hito], hito)).toEqual(["sin_fecha"]);
  });

  it("dos plazos sin fecha y una tarea sin fecha de una oferta sin plazo cuelgan de ella", () => {
    const oferta = item({ banda: "sin_fecha", dias_restantes: null });
    const suyos = [hitoSinFecha(oferta), hitoSinFecha(oferta), tarea(null, { pursuit_id: oferta.pursuit_id })];
    const { tiras } = repartir([oferta, ...suyos]);
    expect(tiras.at(-1)!.compromisos).toEqual([{ item: oferta, cuelgan: suyos }]);
  });

  it("la tarea vencida no se esconde bajo su oportunidad por cerrar", () => {
    const porCerrar = aDias(-3, { banda: "plazo_pasado" });
    const vencida = tarea(-3, { pursuit_id: porCerrar.pursuit_id });
    const { tiras } = repartir([vencida, porCerrar]);
    expect(tiras[0]).toMatchObject({
      clave: "atrasado",
      compromisos: [{ item: vencida, cuelgan: [] }],
      segundo: [{ item: porCerrar, cuelgan: [] }],
    });
  });

  it("dentro del 16 al 30 solo cuelga lo del mismo día", () => {
    const oferta = aDias(28);
    const mismoDia = tarea(28, { pursuit_id: oferta.pursuit_id });
    const otroDia = tarea(18, { pursuit_id: oferta.pursuit_id });
    const { tiras } = repartir([oferta, otroDia, mismoDia]);
    expect(tiras.at(-1)!.compromisos).toEqual([
      { item: otroDia, cuelgan: [] },
      { item: oferta, cuelgan: [mismoDia] },
    ]);
  });
});

describe("los contratos por renovar y lo anticipado", () => {
  it.each([
    ["con la ventana abierta", contrato(-60), "cinta"],
    ["con la ventana a 20 días", contrato(20), "cinta"],
    ["ya preparado, que acaba en 10 días", contrato(10, { due_kind: "fin_contrato" }), "cinta"],
    ["sin fecha de fin", contrato(null), "sin_fecha"],
    ["anticipado con la ventana abierta", anticipada(-10), "cinta"],
    ["anticipado con la ventana a 20 días", anticipada(20), "cinta"],
    ["anticipado con la ventana a 90 días", anticipada(90), "despues"],
  ])("%s → %s", (_caso, compromiso, donde) => {
    expect(dondeEsta([compromiso], compromiso)).toEqual([donde]);
  });

  it("en la cinta va primero el que antes acaba, y al final el que no se sabe", () => {
    const fines = ["2027-06-30", null, "2027-02-12"];
    const { cinta } = repartir(fines.map((fin) => contrato(-5, { fecha_fin_efectiva: fin })));
    expect(cinta.map(({ item: { fecha_fin_efectiva } }) => fecha_fin_efectiva)).toEqual([
      "2027-02-12",
      "2027-06-30",
      null,
    ]);
  });
});

describe("con qué tira se entra", () => {
  const lejos = () => aDias(60);
  const atrasada = () => tarea(-2);
  const sinFecha = () => item({ banda: "sin_fecha", dias_restantes: null });

  it.each([
    ["nada", [], "hoy"],
    ["algo hoy y algo atrasado", [atrasada(), aDias(0), aDias(3)], "hoy"],
    ["algo dentro de tres días y algo atrasado", [atrasada(), aDias(3)], "dia-3"],
    ["solo del 16 al 30 y atrasado", [atrasada(), aDias(20)], "quincena"],
    ["solo más adelante y atrasado", [atrasada(), lejos()], "despues"],
    ["solo atrasado y sin fecha", [atrasada(), sinFecha()], "atrasado"],
    ["solo por cerrar", [aDias(-3, { banda: "plazo_pasado" })], "atrasado"],
    ["solo sin fecha", [sinFecha()], "hoy"],
  ])("con %s se abre %s", (_caso, items, clave) => {
    expect(tiraDeEntrada(repartir(items), null)).toBe(clave);
  });

  it("con un contador puesto, la primera de izquierda a derecha que lo tiene, contando lo que cuelga", () => {
    const oferta = aDias(4);
    const suya = tarea(4, { pursuit_id: oferta.pursuit_id, cuenta_en: ["accion_vencida"] });
    const abanico = repartir([aDias(2), oferta, suya, aDias(9, { cuenta_en: ["accion_vencida"] })]);
    expect(tiraDeEntrada(abanico, "accion_vencida")).toBe("dia-4");
    expect(cuentaEn({ item: oferta, cuelgan: [suya] }, "accion_vencida")).toBe(true);
    expect(cuentaEn({ item: oferta, cuelgan: [] }, "accion_vencida")).toBe(false);
  });

  it("si solo cuenta algo de la cinta, se abre la de siempre", () => {
    const abanico = repartir([aDias(2), anticipada(-10, { cuenta_en: ["sin_paso"] })]);
    expect(tiraDeEntrada(abanico, "sin_paso")).toBe("dia-2");
  });
});
