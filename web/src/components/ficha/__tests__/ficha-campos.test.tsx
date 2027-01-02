import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { FichaCalendario, FichaCampos } from "../ficha-campos";

describe("FichaCampos", () => {
  const licitacion = { id_externo: "EXP-1" } as LicitacionDetail;
  const pago = (dias: number) => ({
    administracion: "Ayuntamiento de Getafe",
    dias,
    periodo: "2026-10",
    fuente_url: "https://www.hacienda.gob.es/cdi/pmp/publicacion-pmp-2026-10.xlsx",
  });

  it("dice a cuántos días paga la administración, y sin dato no dice nada", () => {
    const { rerender } = render(<FichaCampos licitacion={licitacion} variante="completa" />);
    expect(screen.queryByText("Pago a proveedores")).toBeNull();

    rerender(<FichaCampos licitacion={{ ...licitacion, pago: pago(32.53) }} variante="completa" />);
    expect(screen.getByText("Paga a 33 días")).toBeInTheDocument();

    // 0,35 días es una cifra de verdad: redondeada sería un cero.
    rerender(<FichaCampos licitacion={{ ...licitacion, pago: pago(0.35) }} variante="completa" />);
    expect(screen.getByText("Paga en menos de un día")).toBeInTheDocument();
  });
});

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
