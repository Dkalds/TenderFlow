import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { StatusBadge } from "@/components/ui/status-badge";

describe("StatusBadge — null / undefined value", () => {
  it("renders a dash for null value", () => {
    const { container } = render(<StatusBadge value={null} />);
    expect(container.textContent).toBe("-");
  });

  it("renders a dash for undefined value", () => {
    const { container } = render(<StatusBadge value={undefined} />);
    expect(container.textContent).toBe("-");
  });

  it("renders a dash for empty string", () => {
    const { container } = render(<StatusBadge value="" />);
    expect(container.textContent).toBe("-");
  });
});

describe("StatusBadge — estado kind (default)", () => {
  it.each([
    ["Publicada", "text-info"],
    ["En plazo", "text-info"],
    ["Adjudicada", "text-success"],
    ["Resuelta", "text-success"],
    ["Desierta", "text-muted-foreground"],
    ["Anulada", "text-destructive"],
    // Un estado que no está en la tabla cae en el tono neutro.
    ["Desconocida", "text-muted-foreground"],
  ])("%s es un Badge (span) del tono del estado: %s", (estado, tono) => {
    render(<StatusBadge value={estado} />);
    const chapa = screen.getByText(estado);
    expect(chapa.tagName).toBe("SPAN");
    expect(chapa).toHaveClass(tono);
  });

  it("has aria-label for estado", () => {
    render(<StatusBadge value="Publicada" />);
    expect(screen.getByLabelText("Estado: Publicada")).toBeInTheDocument();
  });
});

describe("StatusBadge — estado kind, código canónico", () => {
  // El detalle de una licitación pasa `l.estado`, que es el código de la
  // columna. Con el mapa indexado sólo por etiquetas la chapa salía neutra,
  // sin icono y rotulada "PUB".
  it("renders the label, not the raw code", () => {
    render(<StatusBadge value="PUB" />);
    expect(screen.getByText("Publicada")).toBeInTheDocument();
    expect(screen.queryByText("PUB")).not.toBeInTheDocument();
  });

  it("labels the states canonised in v91", () => {
    render(<StatusBadge value="AGR" />);
    expect(screen.getByText("Publicación agregada")).toBeInTheDocument();
  });

  it("uses the label in the aria-label too", () => {
    render(<StatusBadge value="ADJ" />);
    expect(screen.getByLabelText("Estado: Adjudicada")).toBeInTheDocument();
  });

  it("picks up the icon for a code", () => {
    const { container } = render(<StatusBadge value="ADJ" showIcon />);
    expect(container.querySelector("svg")).toBeInTheDocument();
  });

  it("leaves an unknown state as-is", () => {
    render(<StatusBadge value="FASE NUEVA" />);
    expect(screen.getByText("FASE NUEVA")).toBeInTheDocument();
  });
});

describe("StatusBadge — band kind", () => {
  it("has aria-label for band", () => {
    render(<StatusBadge value="Caliente" kind="band" />);
    expect(screen.getByLabelText("Puntuación: Caliente")).toBeInTheDocument();
  });
});

describe("StatusBadge — showIcon", () => {
  it("renders without icon by default (showIcon=false)", () => {
    const { container } = render(<StatusBadge value="Publicada" />);
    // Should not render an SVG icon
    expect(container.querySelector("svg")).toBeNull();
  });

  it("renders with icon when showIcon=true and icon is available", () => {
    const { container } = render(<StatusBadge value="Publicada" showIcon />);
    expect(container.querySelector("svg")).toBeInTheDocument();
  });

  it("renders dot indicator when showIcon=false", () => {
    const { container } = render(<StatusBadge value="Publicada" showIcon={false} />);
    // The dot span has specific aria-hidden attribute
    expect(container.querySelector("[aria-hidden=true]")).toBeInTheDocument();
  });

  it("applies custom className", () => {
    const { container } = render(<StatusBadge value="Publicada" className="extra-class" />);
    expect(container.firstChild).toHaveClass("extra-class");
  });
});

describe("StatusBadge — la banda es el chip único de banda", () => {
  it("delega en ChipBanda, sobre los tokens de puntuación", () => {
    const { container } = render(<StatusBadge value="Caliente" kind="band" />);
    const chip = container.querySelector('[data-slot="chip-banda"]');
    expect(chip).not.toBeNull();
    expect(chip?.className).toContain("--score-hot");
    // Una banda alta no es un error: sin la variante destructiva.
    expect(chip?.className).not.toMatch(/destructive/);
  });

  it("sin iconos del tiempo, ni siquiera con showIcon", () => {
    const { container } = render(<StatusBadge value="Tibia" kind="band" showIcon />);
    expect(container.querySelector("svg")).toBeNull();
  });
});
