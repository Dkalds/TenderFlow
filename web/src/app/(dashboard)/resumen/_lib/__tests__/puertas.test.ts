/** La cifra de cada puerta y lo que dice cuando no hay ninguna. */
import { describe, expect, it } from "vitest";
import type { PipelineAgenda, PursuitMetrics } from "@/hooks/use-pursuits";
import type { ScoringSignals } from "@/hooks/use-radar";
import type { ScoredOpportunity } from "@/lib/api-types";
import { puertaAgenda, puertaLicitaciones, puertaOportunidades, puertaRadar } from "../puertas";

describe("la Agenda", () => {
  const CERO = { go_no_go: 0, accion_vencida: 0, plazo_semana: 0, sin_paso: 0, plazo_pasado: 0 };
  const agenda = (contadores: Partial<typeof CERO>) =>
    ({ contadores: { ...CERO, ...contadores }, kpis: { go_no_go_pendientes: 99 } }) as PipelineAgenda;

  it.each([
    [{ go_no_go: 1 }, "go_no_go", "1", "decisión Go/No-Go"],
    [{ accion_vencida: 1 }, "accion_vencida", "1", "acción de hoy o vencida"],
    [{ plazo_semana: 1 }, "plazo_semana", "1", "oferta por presentar en 7 días"],
    [{ sin_paso: 1 }, "sin_paso", "1", "oportunidad sin próxima acción"],
    // Se les pasó el plazo sin oferta: lo que queda es cerrarlas.
    [{ plazo_pasado: 3 }, "plazo_pasado", "3", "oportunidades por cerrar"],
    // La decisión parada va delante aunque haya más de lo otro.
    [
      { go_no_go: 2, plazo_semana: 5, sin_paso: 9 },
      "go_no_go",
      "2",
      "decisiones Go/No-Go y 5 ofertas por presentar en 7 días",
    ],
    [
      { accion_vencida: 3, sin_paso: 1 },
      "accion_vencida",
      "3",
      "acciones de hoy o vencidas y 1 oportunidad sin próxima acción",
    ],
  ])("con %j lleva a ese filtro con su cifra", (contadores, filtro, numero, texto) => {
    expect(puertaAgenda(agenda(contadores))).toEqual({
      destino: "Agenda",
      href: `/mi-pipeline?filtro=${filtro}`,
      numero,
      texto,
    });
  });

  it("sin nada que atender no enseña un cero, ni dice que no quede nada: puede haber avisos por triar", () => {
    expect(puertaAgenda(agenda({}))).toEqual({
      destino: "Agenda",
      href: "/mi-pipeline",
      numero: null,
      texto: "Nada urgente",
    });
  });

  it("con una API anterior, sin contadores, cuenta con los `kpis`", () => {
    const kpis = { go_no_go_pendientes: 0, acciones_hoy: 0, vence_semana: 4, sin_proxima_accion: 2 };
    expect(puertaAgenda({ kpis } as PipelineAgenda)).toMatchObject({
      href: "/mi-pipeline?filtro=plazo_semana",
      numero: "4",
      texto: "ofertas por presentar en 7 días y 2 oportunidades sin próxima acción",
    });
  });
});

describe("el Radar", () => {
  const conBandas = (...bandas: string[]) =>
    bandas.map((band, i) => ({ band, id_externo: `EXP-${i}` }) as ScoredOpportunity);
  const NADA = new Set<string>();

  it.each([
    ["varias calientes", conBandas("Caliente", "Caliente", "Tibia"), 40, "2", "calientes por revisar"],
    ["una sola", conBandas("Caliente", "Atractiva"), 2, "1", "caliente por revisar"],
    ["todas las que llegan, y hay más", conBandas("Caliente", "Caliente"), 40, "2+", "calientes por revisar"],
    ["todas las que llegan, y no hay más", conBandas("Caliente", "Caliente"), 2, "2", "calientes por revisar"],
    ["ninguna", conBandas("Tibia"), 40, null, "Nada caliente por revisar"],
    ["ninguna licitación", [], 0, null, "Nada caliente por revisar"],
  ])("con %s", (_caso, items, total, numero, texto) => {
    expect(puertaRadar({ items, total }, NADA)).toEqual({ destino: "Radar", href: "/radar", numero, texto });
  });

  it("no cuenta las que ya sigues, como su bandeja, y puede seguir habiendo más", () => {
    const items = conBandas("Caliente", "Caliente");
    expect(puertaRadar({ items, total: 40 }, new Set(["EXP-0"]))).toMatchObject({
      numero: "1+",
      texto: "caliente por revisar",
    });
    expect(puertaRadar({ items, total: 40 }, new Set(["EXP-0", "EXP-1"])).numero).toBeNull();
  });

  it("sin perfil no afirma que no haya ninguna que encaje", () => {
    const signals = { perfil: "ok", afinidad_origen: "ninguno" } as ScoringSignals;
    expect(puertaRadar({ items: conBandas("Tibia"), total: 40, signals }, NADA).texto).toBe(
      "Falta tu perfil para saber cuáles encajan",
    );
  });
});

describe("Oportunidades", () => {
  const tablero = (pipeline_value_eur: number, ...estados: [string, number][]) =>
    ({
      pipeline_value_eur,
      oportunidades_por_estado: estados.map(([estado, n]) => ({ estado, n })),
    }) as PursuitMetrics;

  it.each([
    [
      "suma las abiertas, también las presentadas, y no las cerradas",
      tablero(1_200_000, ["preparing", 4], ["submitted", 2], ["won", 7], ["lost", 5], ["withdrawn", 1]),
      "6",
      "oportunidades, 1,2 M € ponderados",
    ],
    ["con una", tablero(90_000, ["identified", 1]), "1", "oportunidad, 90 mil € ponderados"],
    [
      "dice lo que el ponderado deja fuera, como Oportunidades",
      { ...tablero(126_000, ["identified", 4]), pipeline_sin_importe: 2, pipeline_plazo_vencido: 1 },
      "4",
      "oportunidades, 126 mil € ponderados, salvo 2 sin importe comparable y 1 fuera de plazo",
    ],
    // La API suma cero si ninguna declara importe: «0 €» sería falso.
    ["sin importe, una", tablero(0, ["identified", 1]), "1", "oportunidad abierta"],
    ["sin importe, varias", tablero(0, ["identified", 3]), "3", "oportunidades abiertas"],
    ["con todas cerradas", tablero(0, ["won", 7]), null, "Ninguna abierta"],
    ["con una API que no manda el reparto", { pipeline_value_eur: 0 } as PursuitMetrics, null, "Ninguna abierta"],
  ])("%s", (_caso, metricas, numero, texto) => {
    const { texto: dicho, ...puerta } = puertaOportunidades(metricas);
    expect(puerta).toEqual({ destino: "Oportunidades", href: "/oportunidades", numero });
    // `Intl` separa la cifra y la unidad con espacios duros.
    expect(dicho.replace(/\s/g, " ")).toBe(texto);
  });
});

describe("Licitaciones", () => {
  const HOY = "2026-12-31";
  const TODAS = "/detalle?solo_abiertas=true&cierre_desde=2026-12-31";
  const el18 = (count: number) => ({ count, desde: "2026-12-18T09:30:00+00:00" });

  it.each([
    ["sin nuevas", 12_345, el18(0), "12.345", "licitaciones en plazo"],
    ["sin saber cuántas son nuevas", 1, undefined, "1", "licitación en plazo"],
    ["sin saber desde cuándo", 12_345, { count: 3, desde: null }, "12.345", "licitaciones en plazo"],
    ["sin ninguna en plazo", 0, el18(3), null, "Ninguna en plazo"],
  ])("%s lleva a todas las que están en plazo", (_caso, enPlazo, novedades, numero, texto) => {
    expect(puertaLicitaciones(enPlazo, HOY, novedades, null)).toEqual({
      destino: "Licitaciones",
      href: TODAS,
      numero,
      texto,
    });
  });

  it("si todas las que están en plazo son nuevas no repite la cifra", () => {
    expect(puertaLicitaciones(27, HOY, el18(27), "2026-12-19")).toMatchObject({
      numero: "27",
      texto: "nuevas desde el 19 de diciembre",
    });
  });

  // La fecha de publicación no trae hora: lo publicado el mismo día de la marca no cuenta.
  it.each([
    ["varias", el18(27), null, "27", "nuevas desde el 19 de diciembre, de 12.345 en plazo", "2026-12-19"],
    ["una", el18(1), null, "1", "nueva desde el 19 de diciembre, de 12.345 en plazo", "2026-12-19"],
    [
      "las de hoy",
      { count: 4, desde: "2026-12-30T23:30:00+00:00" },
      null,
      "4",
      "nuevas hoy, de 12.345 en plazo",
      "2026-12-31",
    ],
    [
      "un ámbito que empieza después",
      el18(9),
      "2026-12-28",
      "9",
      "nuevas desde el 28 de diciembre, de 12.345 en plazo",
      "2026-12-28",
    ],
    [
      "un ámbito que empieza antes",
      el18(9),
      "2026-12-01",
      "9",
      "nuevas desde el 19 de diciembre, de 12.345 en plazo",
      "2026-12-19",
    ],
  ])("con %s dice desde cuándo, y el enlace abre esas mismas", (_caso, novedades, ambito, numero, texto, desde) => {
    expect(puertaLicitaciones(12_345, HOY, novedades, ambito)).toEqual({
      destino: "Licitaciones",
      href: `${TODAS}&fecha_desde=${desde}`,
      numero,
      texto,
    });
  });
});
