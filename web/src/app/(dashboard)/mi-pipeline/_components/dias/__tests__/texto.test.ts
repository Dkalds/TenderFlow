/** Lo que dice la agenda por días, con el reloj en Madrid. */
import { describe, expect, it } from "vitest";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import {
  contextoDeContrato,
  contextoDeFila,
  diaDeLaTira,
  momentoDeFila,
  nombreDelDia,
  rangoDeFechas,
  textoDelHueco,
  titularDe,
  tituloDeFila,
} from "../texto";

/** En UTC aún es 31 de diciembre; en Madrid ya es viernes 1 de enero, y `dias_restantes` cuenta desde ahí. */
const AHORA = new Date("2026-12-31T23:30:00Z");

let id = 0;
function item(dias: number | null, datos: Partial<PipelineAgendaItem> = {}): PipelineAgendaItem {
  id += 1;
  return {
    kind: "pursuit",
    due_kind: "plazo",
    banda: dias === 0 ? "hoy" : "semana",
    dias_restantes: dias,
    due_date: dias == null ? null : new Date(Date.UTC(2027, 0, 1 + dias)).toISOString().slice(0, 10),
    licitacion_id: `EXP-${id}`,
    pursuit_id: id,
    titulo: "Servicio de SOC provincial",
    organo: "Diputación de Teruel",
    cuenta_en: dias != null && dias >= 0 && dias <= 7 ? ["plazo_semana"] : [],
    ...datos,
  } as PipelineAgendaItem;
}
const sinDecidir = (dias: number, datos: Partial<PipelineAgendaItem> = {}) =>
  item(dias, { cuenta_en: dias <= 7 ? ["plazo_semana", "go_no_go"] : ["go_no_go"], ...datos });
const tarea = (dias: number) =>
  item(dias, { kind: "tarea", banda: dias < 0 ? "vencida" : "hoy", tarea_texto: "Llamar", cuenta_en: [] });
const plazo = (dias: number) => item(dias, { kind: "hito", cuenta_en: [] });
/** Los espacios finos de las cifras, como uno normal. */
const limpio = (texto: string | null) => texto?.replace(/\s/g, " ");

describe("titularDe", () => {
  const dice = (filas: PipelineAgendaItem[], importe?: number) => titularDe(filas, importe, AHORA);

  it.each([
    [[], "Hoy, nada pendiente.", "En siete días no cierra ninguna."],
    [[tarea(0), tarea(0), tarea(-1)], "Hoy, dos tareas y una atrasada.", "En siete días no cierra ninguna."],
    [[tarea(-1)], "Hoy, una tarea atrasada.", "En siete días no cierra ninguna."],
    [[plazo(0), item(3)], "Hoy, un plazo del pliego.", "En siete días cierra una licitación."],
    // El de recurrir lo da la ley, no el pliego.
    [
      [plazo(0), item(0, { kind: "hito", due_kind: "plazo_legal", cuenta_en: [] })],
      "Hoy, dos plazos.",
      "En siete días no cierra ninguna.",
    ],
    [[item(0), tarea(0)], "Hoy cierra una licitación. Una tarea.", "En siete días no cierra ninguna más."],
    [[item(0), sinDecidir(0), item(2)], "Hoy cierran dos licitaciones.", "En siete días cierra otra."],
    [[item(0), item(2), item(3)], "Hoy cierra una licitación.", "En siete días cierran otras dos."],
    [Array.from({ length: 12 }, () => item(5)), "Hoy, nada pendiente.", "En siete días cierran 12 licitaciones."],
  ])("caso %#", (filas, primera, segunda) => {
    expect(dice(filas)).toMatchObject({ primera, segunda });
  });

  it("dice cuántas de cada, lo que hay en juego y la primera en cerrar, con su hora", () => {
    const conBase = { importe_eur: 100_000 };
    const filas = [
      item(6, conBase),
      item(5, { ...conBase, organo: "Ministerio de Hacienda", due_hora: "14:00" }),
      sinDecidir(7, conBase),
    ];
    expect(limpio(dice(filas, 2_600_000).frase)).toBe(
      "Dos ofertas por presentar y una por decidir, con 2,6 M € en juego. La primera en cerrar: Ministerio de Hacienda, el miércoles 6 a las 14:00.",
    );
  });

  it("si a la suma le falta alguna, lo dice", () => {
    const filas = [item(1, { importe_eur: 2_600_000 }), item(2, { importe_eur: null, importe_publicado: 5_000_000 })];
    expect(limpio(dice(filas, 2_600_000).frase)).toContain("con 2,6 M € en juego (sin contar una). La primera");
  });

  it("sin importe publicado no dice «0 €»", () => {
    expect(dice([item(1)], 0).frase).toBe("Una oferta por presentar: Diputación de Teruel, mañana.");
  });

  it("si nada cierra en siete días dice qué viene después; sin nada, calla", () => {
    expect(dice([item(20)]).frase).toBe("La siguiente en cerrar: Diputación de Teruel, el 21 de enero.");
    expect(dice([tarea(3)]).frase).toBeNull();
  });

  it("apunta a la primera de la semana sin decidir, no a una que cierra dentro de un mes", () => {
    const primera = sinDecidir(6);
    expect(dice([sinDecidir(7), primera]).urge).toEqual({
      item: primera,
      pie: "Diputación de Teruel cierra el jueves 7 y aún está sin decidir.",
    });
    expect(dice([sinDecidir(25), item(2)]).urge).toBeNull();
  });
});

describe("los días", () => {
  it("el rango nombra los dos meses cuando cambia en medio", () => {
    expect(rangoDeFechas(0, 6, AHORA)).toBe("Del 1 al 7 de enero");
    expect(rangoDeFechas(27, 33, AHORA)).toBe("Del 28 de enero al 3 de febrero");
  });

  it("los huecos, de uno o de varios días", () => {
    expect(textoDelHueco(2, 2, AHORA)).toBe("Nada el domingo 3");
    expect(textoDelHueco(7, 9, AHORA)).toBe("Nada del viernes 8 al domingo 10");
  });

  it.each([
    [0, "Hoy", "Viernes 1 de enero"],
    [1, "Mañana", "Sábado 2"],
    [5, "Miércoles 6", "En 5 días"],
    [20, "21 de enero", "En 20 días"],
    [370, "6 de enero de 2028", "En 370 días"],
  ])("a %d días", (dia, titulo, detalle) => {
    expect(nombreDelDia(dia, AHORA)).toEqual({ titulo, detalle });
  });

  it("un día de la tira lleva su rótulo corto y el entero", () => {
    expect(diaDeLaTira(0, AHORA)).toEqual({ corta: "vie", larga: "Hoy, viernes", numero: "1", mes: "enero" });
    expect(diaDeLaTira(6, AHORA)).toEqual({ corta: "jue", larga: "Jueves", numero: "7", mes: "enero" });
  });
});

describe("cada fila", () => {
  const contexto = (uno: PipelineAgendaItem, opciones: Partial<Parameters<typeof contextoDeFila>[1]> = {}) =>
    contextoDeFila(uno, { conResponsable: false, ahora: AHORA, ...opciones });

  it("dice qué hacer y de quién es; sin órgano, lo que se compra", () => {
    expect(tituloDeFila(item(3))).toBe("Presentar la oferta · Diputación de Teruel");
    expect(tituloDeFila(sinDecidir(3))).toBe("Decidir si te presentas · Diputación de Teruel");
    expect(tituloDeFila(item(0, { banda: "plazo_pasado" }))).toBe("¿Presentasteis la oferta? · Diputación de Teruel");
    expect(tituloDeFila(item(3, { organo: null }))).toBe("Presentar la oferta · Servicio de SOC provincial");
    expect(tituloDeFila(tarea(0))).toBe("Llamar");
  });

  it("sin órgano no repite el objeto ni deja un separador suelto", () => {
    expect(contexto(item(3, { organo: null }))).toBe("");
    expect(contexto(item(3, { organo: null, tareas_abiertas: 1 }))).toBe("Queda 1 tarea");
  });

  it("una oferta dice lo que le falta", () => {
    expect(contexto(item(3, { tareas_abiertas: 2 }))).toBe("Servicio de SOC provincial · Quedan 2 tareas");
    expect(contexto(item(3, { cuenta_en: ["sin_paso"] }))).toBe("Servicio de SOC provincial · Sin próxima tarea");
  });

  it("una tarea dice de quién es y cuándo cierra su oferta, si aún se puede presentar", () => {
    expect(contexto(tarea(0), { oferta: item(5) })).toBe("Diputación de Teruel · cierra el miércoles 6");
    expect(contexto(tarea(0), { oferta: item(0, { banda: "plazo_pasado" }) })).toBe("Diputación de Teruel");
  });

  it("nombra a quien la lleva solo si hay más de una persona", () => {
    const suya = tarea(0);
    suya.responsible_name = "Ana";
    expect(contexto(suya)).toBe("Diputación de Teruel");
    expect(contexto(suya, { conResponsable: true })).toBe("Diputación de Teruel · La lleva Ana");
  });

  it("la hora, o cuánto hace que venció", () => {
    expect(momentoDeFila(item(3, { due_hora: "14:00" }))).toBe("hasta las 14:00");
    expect(momentoDeFila(tarea(-1))).toBe("venció ayer");
    expect(momentoDeFila(tarea(-4))).toBe("venció hace 4 días");
    expect(momentoDeFila(item(3))).toBeNull();
  });

  it("un contrato dice qué toca con su nuevo concurso, cuándo acaba y si la fecha es estimada", () => {
    const contrato = (dias: number | null, fin: string | null, datos: Partial<PipelineAgendaItem> = {}) =>
      contextoDeContrato(
        item(dias, {
          kind: "contrato",
          due_kind: "relicitacion",
          fecha_fin_efectiva: fin,
          fecha_fin_origen: fin ? "duracion" : null,
          ...datos,
        }),
        AHORA,
      );
    const margen = {
      relicitacion_desde: "2027-02-01",
      relicitacion_central: "2027-05-20",
      relicitacion_hasta: "2027-08-10",
    };
    expect(contrato(-60, "2027-02-12", margen)).toBe(
      "El nuevo concurso se espera hacia may 2027 · Toca prepararlo ya · Acaba el 12 de febrero · fecha estimada por duración",
    );
    expect(contrato(-60, "2027-02-12", { ...margen, relicitacion_desde: "2026-12-10" })).toContain(
      "El nuevo concurso se espera ya · Toca prepararlo ya",
    );
    expect(contrato(20, "2028-07-19")).toContain("Prepáralo desde el 21 de enero · Acaba el 19 de julio de 2028");
    expect(contrato(-5, null)).toBe("Toca prepararlo ya");
    // Pasada la fecha de fin puede seguir en prórroga: no se dice que acabó.
    expect(contrato(-5, "2026-12-01")).toContain("Debía acabar el 1 de diciembre");
    const publicado = { relicitacion_licitacion_id: "BIS", fecha_fin_origen: "publicada" };
    expect(contrato(20, "2027-02-12", { ...publicado, due_kind: "plazo" })).toBe(
      "El nuevo concurso ya ha salido y cierra el 21 de enero · Acaba el 12 de febrero",
    );
    expect(contrato(null, "2027-02-12", publicado)).toBe("El nuevo concurso ya ha salido · Acaba el 12 de febrero");
  });
});
