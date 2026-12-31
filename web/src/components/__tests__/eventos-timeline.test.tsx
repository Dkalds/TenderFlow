import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { EventosTimeline } from "@/components/eventos-timeline";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

vi.mock("@/lib/api-client", () => ({ fetchWithAuth: vi.fn(() => new Promise(() => {})) }));

/** Sin `items`, la consulta se queda cargando. */
function pintar(items?: unknown[]) {
  const client = crearQueryClientDePrueba();
  if (items) client.setQueryData(["eventos", "L-1"], { items });
  return render(<EventosTimeline licitacionId="L-1" />, { wrapper: conProveedores(client) });
}

function evento(fecha: string, tipo: string, extra: Record<string, unknown> = {}) {
  return {
    fecha,
    tipo,
    campo: null,
    valor_antes: null,
    valor_despues: null,
    importe_delta: null,
    detalle: null,
    ...extra,
  };
}

describe("EventosTimeline", () => {
  it("renders skeletons while loading", () => {
    const { container } = pintar();
    expect(container.querySelector('[data-slot="skeleton"], .tf-shimmer')).not.toBeNull();
  });

  it("renders an empty message when there are no events", () => {
    pintar([]);
    expect(screen.getByText("Sin eventos registrados")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/ni prórroga de este contrato/);
  });

  it("renders events covering the label/variant maps and importe branches", () => {
    pintar([
      evento("2024-01-01", "publicacion"),
      evento("2024-02-01", "adjudicacion", { importe_delta: 100000, detalle: "Adjudicado a ACME" }),
      evento("2024-03-01", "modificacion", {
        campo: "importe",
        valor_antes: "100",
        valor_despues: "120",
        importe_delta: 20000,
      }),
      evento("2024-04-01", "anulacion", { importe_delta: -5000 }),
      evento("2024-05-01", "desconocido"),
    ]);
    // Un tipo que no conoce se pinta tal cual.
    for (const texto of ["Publicación", "Adjudicación", "Adjudicado a ACME", "Modificación", "desconocido"]) {
      expect(screen.getByText(texto)).toBeInTheDocument();
    }
    expect(screen.getByText(/importe: 100 → 120/)).toBeInTheDocument();
    // Lo que sube el contrato va con «+» y en verde; lo que lo baja, en rojo.
    expect(screen.getByText(/^\+20\.000\s€$/)).toHaveClass("text-success");
    expect(screen.getByText(/^-5000\s€$/)).toHaveClass("text-destructive");
    // La adjudicación es el importe del contrato, no una variación: sin signo ni color.
    const adjudicado = screen.getByText(/^100\.000\s€$/);
    expect(adjudicado).not.toHaveClass("text-success");
    expect(adjudicado).not.toHaveClass("text-destructive");
  });
});
