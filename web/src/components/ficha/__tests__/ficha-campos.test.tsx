import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { FichaCalendario } from "../ficha-campos";

const enDias = (dias: number) => new Date(Date.now() + dias * 86_400_000).toISOString();

describe("FichaCalendario", () => {
  it("tiñe la fecha límite, texto y punto, solo en la última semana", () => {
    const { container, rerender } = render(
      <FichaCalendario licitacion={{ fecha_publicacion: enDias(-10), fecha_limite: enDias(12) }} />,
    );
    expect(screen.getByText("12 d para cierre")).toHaveClass("text-muted-foreground");
    expect(container.innerHTML).not.toContain("--urgency-");

    rerender(<FichaCalendario licitacion={{ fecha_publicacion: enDias(-10), fecha_limite: enDias(6) }} />);
    expect(screen.getByText("6 d para cierre")).toHaveClass("text-[hsl(var(--urgency-high))]");
    expect(container.innerHTML).toContain("bg-[hsl(var(--urgency-high))]");
  });
});
