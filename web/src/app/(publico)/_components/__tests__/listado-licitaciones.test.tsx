import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import type { LicitacionPublica } from "@/lib/publico-api";
import { ListadoLicitaciones } from "../listado-licitaciones";

/**
 * El listado de los hubs es la primera pantalla del embudo orgánico, y durante
 * meses mintió en dos campos a la vez: enseñaba el código interno del estado
 * («AGR», «EJEC») como si fuera texto para humanos, y prometía «Hasta el
 * <fecha>» sobre plazos vencidos hacía meses. Estos tests fijan las dos
 * traducciones —no la maquetación de los chips— con el reloj congelado, porque
 * un test que dependa del día en que se ejecuta deja de proteger nada.
 */
function anuncio(extra: Partial<LicitacionPublica> = {}): LicitacionPublica {
  return {
    ref: "abc123",
    titulo: "Servicios de mantenimiento de redes",
    expediente: "EXP/2026/1",
    fuente: "placsp",
    ccaa: "Cataluña",
    ...extra,
  };
}

describe("ListadoLicitaciones", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-08-28T10:00:00+02:00"));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("traduce el estado en vez de publicar el código de la fuente", () => {
    render(<ListadoLicitaciones licitaciones={[anuncio({ estado: "AGR" })]} jsonLdNombre="Hub" />);

    expect(screen.getByText("Publicación agregada")).toBeInTheDocument();
    expect(screen.queryByText("AGR")).not.toBeInTheDocument();
  });

  it("un estado sin traducción no se publica", () => {
    render(<ListadoLicitaciones licitaciones={[anuncio({ estado: "ADM" })]} jsonLdNombre="Hub" />);

    expect(screen.queryByText("ADM")).not.toBeInTheDocument();
  });

  it("la fila no repite lo que ya dice el titular del hub, y conserva lo demás", () => {
    render(
      <ListadoLicitaciones
        licitaciones={[
          anuncio({ organo_contratacion: "Ministerio de Hacienda", cpv: "72263000", provincia: "Madrid" }),
        ]}
        jsonLdNombre="Hub"
        omitir={["Ministerio de Hacienda"]}
      />,
    );

    expect(screen.queryByText("Ministerio de Hacienda")).not.toBeInTheDocument();
    expect(screen.getByText("72263000")).toBeInTheDocument();
    expect(screen.getByText("Madrid")).toBeInTheDocument();
  });

  it("no presenta como vivo un plazo que ya venció", () => {
    render(
      <ListadoLicitaciones
        licitaciones={[anuncio({ estado: "AGR", fecha_limite: "2026-03-03" })]}
        jsonLdNombre="Hub"
      />,
    );

    expect(screen.getByText("Plazo cerrado el 3 mar 2026")).toBeInTheDocument();
    expect(screen.queryByText(/Hasta el/)).not.toBeInTheDocument();
  });

  it("sigue anunciando como abierto el plazo que no ha vencido", () => {
    render(<ListadoLicitaciones licitaciones={[anuncio({ fecha_limite: "2026-12-31" })]} jsonLdNombre="Hub" />);

    expect(screen.getByRole("link")).toHaveTextContent("Hasta el 31 dic 2026 · quedan 125 días");
    expect(screen.queryByText(/Plazo cerrado/)).not.toBeInTheDocument();
  });

  it("no promete días en una adjudicada cuya fecha aún no ha pasado", () => {
    render(
      <ListadoLicitaciones
        licitaciones={[anuncio({ estado: "ADJ", fecha_limite: "2026-08-30" })]}
        jsonLdNombre="Hub"
      />,
    );

    expect(screen.getByText("Ya no admite ofertas")).toBeInTheDocument();
    expect(screen.getByRole("link")).not.toHaveTextContent(/Hasta el|quedan/);
  });

  it("pone en tinta suave lo que ya no admite ofertas, por fecha o por estado, y nada más", () => {
    render(
      <ListadoLicitaciones
        licitaciones={[
          anuncio({ ref: "a", titulo: "Vencida", fecha_limite: "2026-03-03" }),
          anuncio({ ref: "b", titulo: "Adjudicada sin fecha", estado: "ADJ" }),
          anuncio({ ref: "c", titulo: "Abierta", estado: "PUB", fecha_limite: "2026-08-28" }),
          anuncio({ ref: "d", titulo: "Sin fecha", estado: "PUB" }),
        ]}
        jsonLdNombre="Hub"
      />,
    );

    const suave = (name: string) => screen.getByRole("heading", { name }).classList.contains("text-muted-foreground");
    expect(["Vencida", "Adjudicada sin fecha", "Abierta", "Sin fecha"].map(suave)).toEqual([true, true, false, false]);
  });

  it("no excluye del listado el expediente cerrado", () => {
    // Los expedientes vencidos conservan valor de búsqueda: el arreglo es de
    // presentación, no un filtro. Si esta fila desapareciera, se estaría
    // tirando índice a cambio de nada.
    render(
      <ListadoLicitaciones
        licitaciones={[anuncio({ estado: "AGR", fecha_limite: "2026-03-03" })]}
        jsonLdNombre="Hub"
      />,
    );

    expect(screen.getByRole("heading", { name: "Servicios de mantenimiento de redes" })).toBeInTheDocument();
  });

  it("omite el chip de plazo cuando el anuncio no trae fecha límite", () => {
    render(<ListadoLicitaciones licitaciones={[anuncio()]} jsonLdNombre="Hub" />);

    expect(screen.queryByText(/Hasta el/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Plazo cerrado/)).not.toBeInTheDocument();
  });
});
