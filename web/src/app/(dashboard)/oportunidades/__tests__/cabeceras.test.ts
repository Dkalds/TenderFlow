/** Las frases grandes de Oportunidades: lo que dicen y de qué dato salen. */
import { describe, expect, it } from "vitest";
import type { PursuitMetrics } from "@/hooks/use-pursuits";
import type { ContratoCartera } from "@/lib/cartera";
import {
  barraDe,
  cabeceraContratos,
  concursoEnCorto,
  ejeDeMeses,
  haTerminado,
  ordenarContratos,
  pideRenovacion,
} from "../_lib/contratos";
import { cabeceraResultados, duracion } from "../_lib/embudo";
import { fraseDeDecision, fraseDePlazo, ponderadoDe, resumenEnJuego } from "../_lib/en-juego";
import { oportunidad } from "./oportunidad";

const HOY = Date.parse("2026-10-05T09:00:00Z");
const estado = (nombre: string, n: number, extra: object = {}) => ({
  estado: nombre,
  n,
  proximo_cierre: null,
  importe_eur: 0,
  sin_importe: 0,
  ...extra,
});

describe("En juego", () => {
  it("cuenta por el reparto de la API: abiertas, importe sin ponderar, a la espera y cierre más próximo", () => {
    const resumen = resumenEnJuego({
      oportunidades_por_estado: [
        estado("identified", 3, { importe_eur: 100, proximo_cierre: "2026-10-20" }),
        estado("go_no_go", 2, { importe_eur: 50, sin_importe: 1, proximo_cierre: "2026-10-09" }),
        estado("won", 4, { importe_eur: 900 }),
        estado("withdrawn", 1),
      ],
    } as unknown as PursuitMetrics);
    expect(resumen).toMatchObject({ abiertas: 5, importe: 150, esperan: 2, ganadas: 4, retiradas: 1 });
    expect(resumen.proximoCierre).toBe("2026-10-09");
    expect(resumen.fases.map(({ n }) => n)).toEqual([3, 0, 2, 0, 0]);
    expect(resumen.fases[2].sinImporte).toBe(1);
  });

  it("en «Decisión» solo esperan las que no tienen Go ni No-Go", () => {
    const decididas = { oportunidades_por_estado: [estado("go_no_go", 3, { sin_decidir: 0 })] };
    expect(resumenEnJuego(decididas as unknown as PursuitMetrics).esperan).toBe(0);
  });

  it("el ponderado dice lo que deja fuera, y sin nada que sumar no es cero", () => {
    const metricas = { pipeline_value_eur: 500, pipeline_sin_importe: 2, pipeline_plazo_vencido: 1 };
    const fuera = "salvo 2 sin importe comparable y 1 fuera de plazo";
    expect(ponderadoDe(metricas)).toEqual({ importe: 500, fuera });
    expect(ponderadoDe({ ...metricas, pipeline_value_eur: 0 }).importe).toBeNull();
    const nada = { pipeline_value_eur: 0, pipeline_sin_importe: 0, pipeline_plazo_vencido: 0 };
    expect(ponderadoDe(nada)).toEqual({ importe: 0, fuera: null });
  });

  it("dice cuántas esperan la decisión", () => {
    const limpia = (esperan: number, sinDecidir = esperan) =>
      fraseDeDecision({ esperan, sinDecidir }).replaceAll("\u2060", "");
    expect(limpia(0)).toBe("Todo decidido.");
    expect(limpia(1)).toBe("1 espera tu Go/No-Go.");
    expect(limpia(3, 5)).toBe("3 esperan tu Go/No-Go.");
    expect(limpia(0, 2)).toBe("2 aún sin decidir.");
  });

  it("sin nada en «Decisión» cuenta las que siguen sin decidir en otra fase, y no las presentadas ni cerradas", () => {
    const resumen = resumenEnJuego({
      oportunidades_por_estado: [
        estado("identified", 3, { sin_decidir: 2 }),
        estado("preparing", 2, { sin_decidir: 1 }),
        estado("submitted", 1, { sin_decidir: 1 }),
        estado("lost", 4, { sin_decidir: 4 }),
      ],
    } as unknown as PursuitMetrics);
    expect(resumen).toMatchObject({ esperan: 0, sinDecidir: 3 });
  });

  it("con la lista entera manda la tarjeta, que sabe la hora: un plazo de hoy que ya pasó no se anuncia", () => {
    const pasada = oportunidad({ tender_deadline: "2026-10-05T08:00:00Z", tender_organo: "Ayto. de Vigo" });
    const manana = oportunidad({ tender_deadline: "2026-10-06T12:00:00Z", tender_organo: "SERGAS" });
    expect(fraseDePlazo("2026-10-05", [pasada, manana], true, HOY)).toBe(
      "Lo siguiente que cierra: SERGAS, mañana a las 14:00.",
    );
    expect(fraseDePlazo("2026-10-05", [pasada], true, HOY)).toBeNull();
  });

  it("con la lista recortada manda el día de la API, y sin nombre si esa tarjeta no se ve", () => {
    const lejana = oportunidad({ tender_deadline: "2026-11-20", tender_organo: "SERGAS" });
    expect(fraseDePlazo("2026-10-12", [lejana], false, HOY)).toBe("Lo siguiente cierra el 12 de octubre.");
    expect(fraseDePlazo(null, [], true, HOY)).toBeNull();
  });
});

const contrato = (cambios: Partial<ContratoCartera>): ContratoCartera => ({
  id: 1,
  organization_id: 1,
  pursuit_id: 1,
  licitacion_id: "L1",
  prorrogas_aplicadas: 0,
  ...cambios,
});
const DIA = "2026-10-05";
const PRIMERO = contrato({
  id: 2,
  organo_contratacion: "Puertos del Estado",
  importe_adjudicado: 100,
  fecha_inicio: "2025-01-01",
  fecha_fin_efectiva: "2027-02-01",
  meses_restantes: 3,
  relicitacion_preparar: "2026-05-01",
  relicitacion_desde: "2026-08-01",
  relicitacion_central: "2026-09-15",
  relicitacion_hasta: "2026-11-01",
});
/** Con prórroga: el concurso se espera después de la fecha de fin. */
const CON_PRORROGA = contrato({
  ...PRIMERO,
  relicitacion_preparar: "2027-02-01",
  relicitacion_desde: "2027-05-01",
  relicitacion_central: "2027-10-15",
  relicitacion_hasta: "2028-03-01",
});
const PUBLICADO = contrato({
  ...PRIMERO,
  relicitacion_preparar: null,
  relicitacion_desde: null,
  relicitacion_central: null,
  relicitacion_hasta: null,
  relicitacion_licitacion_id: "L1-BIS",
  relicitacion_limite: "2027-03-10",
});

describe("Contratos", () => {
  it("ordena los vivos por su fin, luego los que no tienen fecha y al final los terminados", () => {
    const lista = [
      contrato({ id: 1, fecha_fin_efectiva: "2026-01-01" }),
      contrato({ id: 3 }),
      contrato({ id: 4, fecha_fin_efectiva: "2028-01-01" }),
      PRIMERO,
    ];
    expect(ordenarContratos(lista, DIA).map(({ id }) => id)).toEqual([2, 4, 3, 1]);
  });

  it("la cabecera cuenta con el resumen y nombra al que acaba antes, con su nuevo concurso", () => {
    expect(cabeceraContratos(3, [PRIMERO], DIA)).toEqual({
      primera: "3 contratos vivos.",
      segunda: "El primero acaba el 1 feb 2027.",
      espera: true,
      detalle: "Es el de Puertos del Estado. Su nuevo concurso se espera ya.",
    });
    expect(cabeceraContratos(0, [], DIA)).toMatchObject({ primera: "Ningún contrato vivo.", segunda: null });
    expect(cabeceraContratos(null, [], DIA).primera).toBe("Contratos en ejecución.");
  });

  it("con la renovación preparada deja de pedir nada", () => {
    const enMarcha = { ...PRIMERO, renovacion_pursuit_id: 8 };
    expect(pideRenovacion(PRIMERO, DIA)).toBe(true);
    expect(pideRenovacion(enMarcha, DIA)).toBe(false);
    expect(cabeceraContratos(1, [enMarcha], DIA)).toMatchObject({
      segunda: "Acaba el 1 feb 2027.",
      espera: false,
      detalle: "Es de Puertos del Estado. Su renovación ya está en marcha.",
    });
  });

  it("pide la renovación desde que toca prepararse hasta que el contrato termina", () => {
    expect(pideRenovacion(PRIMERO, "2026-04-30")).toBe(false);
    expect(pideRenovacion(PRIMERO, "2026-05-01")).toBe(true);
    expect(pideRenovacion(PRIMERO, "2026-12-01")).toBe(true);
    expect(pideRenovacion(PRIMERO, "2027-02-02")).toBe(false);
  });

  it("pasada su fecha de fin sigue vivo mientras su nuevo concurso pueda salir", () => {
    const hoy = "2027-06-01";
    expect(haTerminado(PRIMERO, hoy)).toBe(true);
    expect(haTerminado(CON_PRORROGA, hoy)).toBe(false);
    expect(haTerminado(CON_PRORROGA, "2028-03-02")).toBe(true);
    expect(pideRenovacion(CON_PRORROGA, hoy)).toBe(true);
    expect(cabeceraContratos(1, [CON_PRORROGA], hoy)).toMatchObject({
      segunda: "Debía acabar el 1 feb 2027.",
      detalle: "Es de Puertos del Estado. Su nuevo concurso se espera ya.",
    });
  });

  it("con el nuevo concurso publicado la pide hasta que acaba su plazo", () => {
    expect(pideRenovacion(PUBLICADO, DIA)).toBe(true);
    expect(pideRenovacion(PUBLICADO, "2027-03-10")).toBe(true);
    expect(pideRenovacion(PUBLICADO, "2027-03-11")).toBe(false);
    expect(pideRenovacion({ ...PUBLICADO, fecha_fin_efectiva: "2028-01-01" }, "2027-03-11")).toBe(false);
    // Publicado sin plazo: como en la Agenda, no se sabe si aún se puede ir.
    expect(pideRenovacion({ ...PUBLICADO, relicitacion_limite: null }, DIA)).toBe(false);
    expect(cabeceraContratos(1, [PUBLICADO], DIA).detalle).toBe(
      "Es de Puertos del Estado. Su nuevo concurso ya ha salido.",
    );
  });

  it.each<[string, ContratoCartera, string, string | null]>([
    ["por venir", CON_PRORROGA, DIA, "Concurso hacia oct 2027"],
    ["en su margen", PRIMERO, DIA, "Concurso: se espera ya"],
    ["pasado el margen", PRIMERO, "2026-12-01", "Concurso: no consta todavía"],
    ["publicado", PUBLICADO, DIA, "Concurso ya publicado"],
    ["preparado", { ...PRIMERO, renovacion_pursuit_id: 8 }, DIA, "Renovación en marcha"],
    ["terminado", PRIMERO, "2027-02-02", null],
    ["sin estimar", contrato({ fecha_fin_efectiva: "2027-02-01" }), DIA, null],
  ])("la fila dice en corto su nuevo concurso: %s", (_caso, uno, hoy, dice) => {
    expect(concursoEnCorto(uno, hoy)).toBe(dice);
  });

  it("la barra va de su inicio a su fin dentro del eje; sin fecha de fin no hay barra", () => {
    const eje = ejeDeMeses(DIA);
    const barra = barraDe(PRIMERO, eje, 200)!;
    expect(barra.desde).toBe(0);
    expect(barra.hasta).toBeGreaterThan(eje.hoy);
    expect(barra.grosor).toBe(18);
    expect(barra.concurso!.desde).toBeLessThan(eje.hoy);
    expect(barra.concurso!.hasta).toBeGreaterThan(eje.hoy);
    expect(barraDe(contrato({ importe_adjudicado: 5 }), eje, 5)).toBeNull();
    // Sin inicio no se sabe lo anterior: arranca en hoy.
    expect(barraDe({ ...PRIMERO, fecha_inicio: null }, eje, 0)!.desde).toBe(eje.hoy);
  });
});

describe("Resultados", () => {
  const metricas = (cambios: Partial<PursuitMetrics>) =>
    ({
      pursuits_identified: 12,
      pursuits_submitted: 8,
      pursuits_won: 0,
      pursuits_lost: 0,
      pursuits_desiertas: 0,
      perdidas_n_minimo: 5,
      oportunidades_por_estado: [],
      ...cambios,
    }) as unknown as PursuitMetrics;
  const motivos = (...filas: [string, number, number][]) =>
    filas.map(([motivo, n, pct]) => ({ motivo, n, pct })) as PursuitMetrics["perdidas_por_motivo"];

  it.each<[string, Partial<PursuitMetrics>]>([
    ["Nada en este periodo.", { pursuits_identified: 0 }],
    ["Nada resuelto todavía.", {}],
    ["Una resuelta, y ganada.", { pursuits_won: 1 }],
    ["Una resuelta, y perdida.", { pursuits_lost: 1 }],
    ["Ninguna ganada de 3.", { pursuits_lost: 3 }],
    ["Has ganado las 4 resueltas.", { pursuits_won: 4 }],
    ["Has ganado 3 de 8.", { pursuits_won: 3, pursuits_lost: 5 }],
    // Las desiertas no las ganó nadie: ni cuentan ni se pierden.
    ["Has ganado 3 de 6.", { pursuits_won: 3, pursuits_lost: 5, pursuits_desiertas: 2 }],
  ])("%s", (primera, cambios) => {
    expect(cabeceraResultados(metricas(cambios)).primera).toBe(primera);
  });

  it("el motivo solo se dice cuando uno manda de verdad", () => {
    const con = (filas: PursuitMetrics["perdidas_por_motivo"]) =>
      cabeceraResultados(metricas({ pursuits_won: 1, pursuits_lost: 6, perdidas_por_motivo: filas })).segunda;
    expect(con(motivos(["precio", 4, 0.67], ["plazo", 2, 0.33]))).toBe("Pierdes por precio.");
    expect(con(motivos(["solvencia", 3, 0.4], ["precio", 2, 0.3]))).toBe("Pierdes sobre todo por solvencia.");
    expect(con(motivos(["precio", 3, 0.5], ["plazo", 3, 0.5]))).toBeNull();
    expect(con(motivos(["otro", 5, 0.8], ["plazo", 1, 0.2]))).toBeNull();
    expect(con([])).toBeNull();
  });

  it("sin motivo, lo que espera resultado", () => {
    const esperando = metricas({ oportunidades_por_estado: [estado("submitted", 2)] } as Partial<PursuitMetrics>);
    expect(cabeceraResultados(esperando)).toMatchObject({ segunda: "2 esperan resultado.", espera: false });
  });

  it("la mediana de decisión, en la unidad que se lee mejor", () => {
    expect([duracion(null), duracion(30), duracion(144)]).toEqual([null, "30 h", "6 días"]);
  });
});
