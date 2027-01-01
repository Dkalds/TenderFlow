import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { Comparator } from "@/components/comparator";
import type { LicitacionDetail } from "@/lib/licitacion-detail";

const EXT1 = {
  id_externo: "EXT-1",
  titulo: "Suministro de equipos",
  importe: 100000,
  estado: "PUB",
  tecnologia: "Cloud",
  tipo_contrato: "Suministros",
  fecha_limite: "2024-02-01",
} as LicitacionDetail;
const EXT2 = { ...EXT1, id_externo: "EXT-2", importe: 250000 };
const FICHAS = { name: "Comparar también las fichas del pliego" };

describe("Comparator", () => {
  it("shows an empty message when there are no items", () => {
    render(<Comparator items={[]} onClose={() => {}} />);
    expect(screen.getByText("No hay licitaciones para comparar.")).toBeInTheDocument();
  });

  it("pinta una fila por campo y una columna por expediente, y las fichas del pliego solo a petición (F2.8)", () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    render(<Comparator items={[EXT1, EXT2]} onClose={() => {}} />);
    for (const texto of ["Comparar licitaciones", "EXT-1", "EXT-2", "Importe", "Órgano de contratación"]) {
      expect(screen.getByText(texto)).toBeInTheDocument();
    }
    // El valor va formateado y con su etiqueta, no con el código de la fuente.
    expect(screen.getAllByText("Suministros")).toHaveLength(2);
    expect(screen.queryByText("PUB")).not.toBeInTheDocument();
    expect(screen.getByRole("button", FICHAS)).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("nombra el expediente y las tecnologías como se leen, no con los códigos de la base", () => {
    const item = { ...EXT1, id_externo: "placsp:1", expediente: "2026/45", tecnologia: "CLOUD_INFRA,DESARROLLO" };
    render(<Comparator items={[item]} onClose={() => {}} />);
    expect(screen.getByText("2026/45")).toBeInTheDocument();
    expect(screen.queryByText("placsp:1")).not.toBeInTheDocument();
    expect(screen.getByText("Infraestructura, cloud y redes · Desarrollo de software")).toBeInTheDocument();
  });

  it("con un solo expediente no ofrece comparar fichas, y se cierra con el botón y con Escape", () => {
    const onClose = vi.fn();
    render(<Comparator items={[EXT1]} onClose={onClose} />);
    expect(screen.queryByRole("button", FICHAS)).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("Cerrar"));
    expect(onClose).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});
