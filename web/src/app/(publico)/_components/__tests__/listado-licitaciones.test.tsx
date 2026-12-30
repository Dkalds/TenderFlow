import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import type { LicitacionPublica } from "@/lib/publico-api";
import { ListadoLicitaciones } from "../listado-licitaciones";

function pintar(extra: Partial<LicitacionPublica> = {}) {
  const anuncio = {
    ref: "abc123",
    titulo: "Servicios de mantenimiento de redes",
    expediente: "EXP/2026/1",
    fuente: "placsp",
    ccaa: "Cataluña",
    ...extra,
  };
  render(<ListadoLicitaciones licitaciones={[anuncio]} jsonLdNombre="Hub" />);
}

describe("ListadoLicitaciones", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-08-28T10:00:00+02:00"));
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("del expediente vencido traduce el estado y dice que el plazo cerró, sin quitarlo del listado", () => {
    pintar({ estado: "AGR", fecha_limite: "2026-03-03" });

    // Los vencidos conservan valor de búsqueda: es presentación, no un filtro.
    expect(screen.getByRole("heading", { name: "Servicios de mantenimiento de redes" })).toBeInTheDocument();
    expect(screen.getByText("Publicación agregada")).toBeInTheDocument();
    expect(screen.queryByText("AGR")).not.toBeInTheDocument();
    expect(screen.getByText("Plazo cerrado el 3 mar 2026")).toBeInTheDocument();
    expect(screen.queryByText(/Hasta el/)).not.toBeInTheDocument();
  });

  it("sigue anunciando como abierto el plazo que no ha vencido", () => {
    pintar({ fecha_limite: "2026-12-31" });

    expect(screen.getByText("Hasta el 31 dic 2026")).toBeInTheDocument();
    expect(screen.queryByText(/Plazo cerrado/)).not.toBeInTheDocument();
  });

  it("omite el chip de plazo cuando el anuncio no trae fecha límite", () => {
    pintar();
    expect(screen.queryByText(/Hasta el|Plazo cerrado/)).not.toBeInTheDocument();
  });
});
