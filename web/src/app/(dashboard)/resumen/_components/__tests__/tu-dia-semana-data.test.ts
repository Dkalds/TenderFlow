import { describe, expect, it } from "vitest";
import { diasDeLaSemana, semanaEnCarriles } from "../tu-dia-semana-data";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";

function item(id: string, urgencia: PipelineAgendaItem["urgencia"], dias: number | null): PipelineAgendaItem {
  return {
    kind: "pursuit",
    urgencia,
    dias_restantes: dias,
    licitacion_id: id,
    titulo: id,
  } as PipelineAgendaItem;
}

// Jueves 8 de octubre de 2026.
const hoy = new Date(2026, 9, 8, 12, 0);

describe("semanaEnCarriles", () => {
  it("pone lo vencido delante, hoy siempre, y un carril por día con algo", () => {
    const tramos = semanaEnCarriles(
      [item("V", "vencida", -1), item("H", "hoy", 0), item("D1", "semana", 1), item("D4", "semana", 4)],
      hoy,
    );
    expect(tramos.map((t) => (t.tipo === "carril" ? t.etiqueta : `libre:${t.etiqueta}`))).toEqual([
      "Vencido",
      "Hoy",
      "vie 9",
      "libre:sáb 10 – dom 11",
      "lun 12",
      "libre:mar 13 – jue 15",
    ]);
  });

  it("conserva el orden del backend dentro de cada carril", () => {
    const tramos = semanaEnCarriles([item("B", "hoy", 0), item("A", "hoy", 0)], hoy);
    const hoyCarril = tramos.find((t) => t.tipo === "carril" && t.etiqueta === "Hoy");
    expect(hoyCarril?.tipo === "carril" && hoyCarril.items.map((i) => i.licitacion_id)).toEqual(["B", "A"]);
  });

  it("sin vencidos no hay carril de vencido, y una semana vacía es un solo hueco", () => {
    const tramos = semanaEnCarriles([], hoy);
    expect(tramos).toHaveLength(2);
    expect(tramos[0]).toMatchObject({ tipo: "carril", etiqueta: "Hoy", items: [] });
    expect(tramos[1]).toMatchObject({ tipo: "libre", etiqueta: "vie 9 – jue 15" });
  });

  it("deja fuera lo que no vence esta semana", () => {
    const tramos = semanaEnCarriles([item("M", "mes", 12), item("S", "sin_fecha", null)], hoy);
    expect(tramos.flatMap((t) => (t.tipo === "carril" ? t.items : []))).toHaveLength(0);
  });
});

describe("diasDeLaSemana", () => {
  it("da hoy y los siete días siguientes, cada uno con lo que vence ese día", () => {
    const dias = diasDeLaSemana(
      [
        item("V", "vencida", -1),
        item("H", "hoy", 0),
        item("D1", "semana", 1),
        item("D1b", "semana", 1),
        item("D7", "semana", 7),
      ],
      hoy,
    );
    expect(dias.map((d) => `${d.etiqueta} ${d.numero}:${d.n}`)).toEqual([
      "hoy 8:1",
      "vie 9:2",
      "sáb 10:0",
      "dom 11:0",
      "lun 12:0",
      "mar 13:0",
      "mié 14:0",
      "jue 15:1",
    ]);
  });

  it("de madrugada cuenta el día de Madrid, no el del servidor (UTC)", () => {
    // Las 00:30 del domingo 27 en Madrid; en UTC todavía es sábado 26.
    const dias = diasDeLaSemana([], new Date("2026-12-26T23:30:00Z"));
    expect(dias.slice(0, 3).map((d) => `${d.etiqueta} ${d.numero}`)).toEqual(["hoy 27", "lun 28", "mar 29"]);
  });

  it("marca el fin de semana y solo hoy como hoy", () => {
    const dias = diasDeLaSemana([], hoy);
    expect(dias.filter((d) => d.findeSemana).map((d) => d.numero)).toEqual([10, 11]);
    expect(dias.filter((d) => d.hoy).map((d) => d.numero)).toEqual([8]);
  });
});
