/**
 * El heatmap del Calendario: cada celda dice su día y su cifra, el tramo de
 * color coincide con la leyenda, y solo un día con cierres lleva a algún sitio.
 */
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { TooltipProvider } from "@/components/ui/tooltip";
import { irA } from "@/test/navegacion-superficial";
import { formatDate } from "@/lib/utils";
import type { DayCell } from "../../_hooks/use-calendario-view";
import { CalendarioHeatmap } from "../calendario-heatmap";

const dia = (dateStr: string, count: number, cambios: Partial<DayCell> = {}): DayCell => ({
  dateStr,
  count,
  esHoy: false,
  proximos7: false,
  ...cambios,
});

function pintar(days: (DayCell | null)[], modo?: "vencimientos" | "publicaciones") {
  return render(
    <CalendarioHeatmap
      weeks={[{ days }]}
      months={[{ label: "Mar", weekIdx: 0 }]}
      selectedYear={2026}
      modo={modo}
      isLoading={false}
    />,
    { wrapper: TooltipProvider },
  );
}

beforeEach(() => irA("/mercado?ccaa=Madrid"));

describe("CalendarioHeatmap", () => {
  it("un día con cierres enlaza a los suyos con el ámbito, fuera del tabulador", () => {
    pintar([dia("2026-03-02", 4), dia("2026-03-03", 0)], "vencimientos");
    const enlace = screen.getByRole("link", { name: `${formatDate("2026-03-02")}: 4 cierres. Ver licitaciones` });
    const destino = new URL(enlace.getAttribute("href")!, "http://x");
    expect(destino.pathname).toBe("/detalle");
    expect(Object.fromEntries(destino.searchParams)).toMatchObject({
      cierre_desde: "2026-03-02",
      cierre_hasta: "2026-03-02",
      ccaa: "Madrid",
    });
    expect(enlace).toHaveAttribute("tabindex", "-1");
    // El día sin cierres se lee, pero no promete un listado vacío.
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(screen.getByRole("img", { name: `${formatDate("2026-03-03")}: 0 cierres` })).toBeInTheDocument();
  });

  it("las publicaciones no enlazan", () => {
    pintar([dia("2026-03-02", 4)], "publicaciones");
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByRole("img", { name: `${formatDate("2026-03-02")}: 4 publicaciones` })).toBeInTheDocument();
  });

  it("hoy lo dice también en su nombre, no solo con el anillo", () => {
    pintar([dia("2026-03-02", 1, { esHoy: true, proximos7: true })]);
    expect(screen.getByRole("img", { name: /\(hoy\)$/ })).toBeInTheDocument();
  });

  it.each([
    [0, "0"],
    [1, "1-2"],
    [2, "1-2"],
    [3, "3"],
    [5, "4-8"],
    [8, "4-8"],
    [30, "9-30"],
  ])("%i se pinta con el color que la leyenda da a «%s»", (count, tramo) => {
    const cuentas = [0, 1, 2, 3, 5, 8, 30];
    pintar(cuentas.map((n, i) => dia(`2026-03-0${i + 2}`, n)));
    const color = (el: Element) => [...el.classList].find((c) => c.startsWith("bg-"));
    const fecha = formatDate(`2026-03-0${cuentas.indexOf(count) + 2}`);
    const celda = screen.getByRole("img", { name: `${fecha}: ${count} publicaciones` });
    const enLeyenda = within(screen.getByRole("list", { name: "Escala, en publicaciones al día" }));
    expect(color(celda)).toBeTruthy();
    expect(color(celda)).toBe(color(enLeyenda.getByText(tramo).previousElementSibling!));
  });

  it("con un solo valor no inventa tramos: el que hay va en el tono más oscuro", () => {
    pintar([dia("2026-03-02", 1), dia("2026-03-03", 1)]);
    const tramos = screen.getAllByRole("listitem").map((li) => li.textContent);
    expect(tramos).toEqual(["0", "1", "publicaciones al día"]);
    expect(screen.getByRole("img", { name: `${formatDate("2026-03-02")}: 1 publicaciones` })).toHaveClass(
      "bg-primary-ramp-4",
    );
  });

  it("un año sin nada lo dice con su unidad", () => {
    render(<CalendarioHeatmap weeks={[]} months={[]} selectedYear={2021} modo="vencimientos" isLoading={false} />);
    expect(screen.getByText("Sin cierres en 2021")).toBeInTheDocument();
  });
});
