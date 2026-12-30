import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { SemanaEnCarriles } from "../tu-dia-semana";
import { diasDeLaSemana, semanaEnCarriles } from "../tu-dia-semana-data";

const item = (id: string, urgencia: PipelineAgendaItem["urgencia"], dias_restantes: number | null) =>
  ({
    kind: "pursuit",
    due_kind: "plazo",
    urgencia,
    dias_restantes,
    licitacion_id: id,
    titulo: `Expediente ${id}`,
  }) as PipelineAgendaItem;

// Jueves 8 de octubre de 2026.
const hoy = new Date(2026, 9, 8, 12, 0);

describe("semanaEnCarriles", () => {
  /** «etiqueta: ids» por carril y «libre etiqueta» por hueco. */
  const leer = (items: PipelineAgendaItem[]) =>
    semanaEnCarriles(items, hoy).map((t) =>
      t.tipo === "libre" ? `libre ${t.etiqueta}` : `${t.etiqueta}: ${t.items.map((i) => i.licitacion_id).join()}`,
    );

  it("lo vencido delante, hoy siempre, un carril por día con algo y el orden del backend en cada uno", () => {
    const vencido = item("V", "vencida", -1);
    const deHoy = [item("H2", "hoy", 0), item("H1", "hoy", 0)];
    expect(leer([vencido, ...deHoy, item("D1", "semana", 1), item("D4", "semana", 4)])).toEqual([
      "Vencido: V",
      "Hoy: H2,H1",
      "vie 9: D1",
      "libre sáb 10 – dom 11",
      "lun 12: D4",
      "libre mar 13 – jue 15",
    ]);
  });

  it.each([
    ["sin nada", []],
    ["con lo que no vence esta semana", [item("M", "mes", 12), item("S", "sin_fecha", null)]],
  ])("%s, hoy va vacío y la semana es un solo hueco", (_caso, items) => {
    expect(leer(items)).toEqual(["Hoy: ", "libre vie 9 – jue 15"]);
  });
});

describe("diasDeLaSemana", () => {
  it("da hoy y los siete días siguientes con lo que vence cada uno, y marca hoy y el fin de semana", () => {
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
    expect(dias.filter((d) => d.findeSemana).map((d) => d.numero)).toEqual([10, 11]);
    expect(dias.filter((d) => d.hoy).map((d) => d.numero)).toEqual([8]);
  });

  it("de madrugada cuenta el día de Madrid, no el del servidor (UTC)", () => {
    // Las 00:30 del domingo 27 en Madrid; en UTC todavía es sábado 26.
    const dias = diasDeLaSemana([], new Date("2026-12-26T23:30:00Z"));
    expect(dias.slice(0, 3).map((d) => `${d.etiqueta} ${d.numero}`)).toEqual(["hoy 27", "lun 28", "mar 29"]);
  });
});

describe("SemanaEnCarriles", () => {
  it("enseña tres compromisos por día, manda el resto a la agenda y junta los días sin nada", () => {
    const items = ["A", "B", "C", "D"].map((id) => item(id, "hoy", 0));
    render(<SemanaEnCarriles tramos={semanaEnCarriles(items, hoy)} />);

    const carril = within(screen.getByRole("heading", { name: "Hoy" }).closest("li")!);
    expect(carril.getAllByRole("link", { name: /Expediente/ })).toHaveLength(3);
    expect(carril.getByRole("link", { name: "1 más en la agenda" })).toHaveAttribute(
      "href",
      "/mi-pipeline?vista=agenda",
    );
    // Cada compromiso abre su ficha y dice qué clase de fecha es la del chip.
    expect(screen.getByRole("link", { name: /Expediente A/ })).toHaveAttribute("href", "/detalle?lic=A");
    expect(screen.getAllByText("Plazo")).toHaveLength(3);
    expect(screen.getAllByText(/Plazo de presentación:/)).toHaveLength(3);
    expect(screen.getByText("vie 9 – jue 15").closest("li")).toHaveTextContent("sin compromisos");
  });
});
