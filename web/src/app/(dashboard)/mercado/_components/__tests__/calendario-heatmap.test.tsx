/**
 * El heatmap del Calendario: cada celda dice su día y su cifra, el tramo de
 * color coincide con la leyenda, y solo un día con cierres lleva a algún sitio.
 */
import { render, screen } from "@testing-library/react";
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
    [3, "3-5"],
    [5, "3-5"],
    [6, "6-10"],
    [10, "6-10"],
    [11, "11-20"],
    [20, "11-20"],
    [21, "21-50"],
    [50, "21-50"],
    [51, "51+"],
  ])("%i se pinta con el color que la leyenda da a «%s»", (count, tramo) => {
    pintar([dia("2026-03-02", count)]);
    const color = (el: HTMLElement) => [...el.classList].find((c) => c.startsWith("bg-"));
    const celda = screen.getByRole("img", { name: `${formatDate("2026-03-02")}: ${count} publicaciones` });
    expect(color(celda)).toBe(color(screen.getByRole("img", { name: tramo })));
  });

  it("un año sin nada lo dice con su unidad", () => {
    render(<CalendarioHeatmap weeks={[]} months={[]} selectedYear={2021} modo="vencimientos" isLoading={false} />);
    expect(screen.getByText("Sin cierres en 2021")).toBeInTheDocument();
  });
});
