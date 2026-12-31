import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import type { LicitacionPublica } from "@/lib/publico-api";
import { ListadoLicitaciones } from "../listado-licitaciones";

function pintar(extra: Partial<LicitacionPublica> = {}, omitir?: string[]) {
  const anuncio = {
    ref: "abc123",
    titulo: "Servicios de mantenimiento de redes",
    expediente: "EXP/2026/1",
    fuente: "placsp",
    ccaa: "Cataluña",
    ...extra,
  };
  render(<ListadoLicitaciones licitaciones={[anuncio]} jsonLdNombre="Hub" omitir={omitir} />);
}

describe("ListadoLicitaciones", () => {
  beforeEach(() => void vi.useFakeTimers({ now: new Date("2026-08-28T10:00:00+02:00") }));

  it("del expediente vencido traduce el estado y dice que el plazo cerró, sin quitarlo del listado", () => {
    pintar({ estado: "AGR", fecha_limite: "2026-03-03" });

    // Los vencidos conservan valor de búsqueda: es presentación, no un filtro.
    expect(screen.getByRole("heading", { name: "Servicios de mantenimiento de redes" })).toBeInTheDocument();
    expect(screen.getByText("Publicación agregada")).toBeInTheDocument();
    expect(screen.queryByText("AGR")).not.toBeInTheDocument();
    expect(screen.getByText("Plazo cerrado el 3 mar 2026")).toBeInTheDocument();
    expect(screen.queryByText(/Hasta el/)).not.toBeInTheDocument();
  });

  it("un estado sin traducción no se publica", () => {
    pintar({ estado: "ADM" });

    expect(screen.queryByText("ADM")).not.toBeInTheDocument();
  });

  it("la fila no repite lo que ya dice el titular del hub, y conserva lo demás", () => {
    pintar({ organo_contratacion: "Ministerio de Hacienda", cpv: "72263000", provincia: "Madrid" }, [
      "Ministerio de Hacienda",
    ]);

    expect(screen.queryByText("Ministerio de Hacienda")).not.toBeInTheDocument();
    expect(screen.getByText("72263000")).toBeInTheDocument();
    expect(screen.getByText("Madrid")).toBeInTheDocument();
  });

  it("sigue anunciando como abierto el plazo que no ha vencido", () => {
    pintar({ fecha_limite: "2026-12-31" });

    expect(screen.getByRole("link")).toHaveTextContent("Hasta el 31 dic 2026 · quedan 125 días");
    expect(screen.queryByText(/Plazo cerrado/)).not.toBeInTheDocument();
  });

  it.each([
    ["vencida", { fecha_limite: "2026-03-03" }, true],
    ["adjudicada sin fecha", { estado: "ADJ" }, true],
    ["adjudicada antes de su fecha", { estado: "ADJ", fecha_limite: "2026-08-30" }, true],
    ["abierta", { estado: "PUB", fecha_limite: "2026-08-28" }, false],
    ["sin fecha", { estado: "PUB" }, false],
  ])("una %s: tinta suave y sin prometer días solo si ya no admite ofertas", (_caso, anuncio, cerrada) => {
    pintar(anuncio);

    expect(screen.getByRole("heading").classList.contains("text-muted-foreground")).toBe(cerrada);
    if (cerrada) expect(screen.getByRole("link")).not.toHaveTextContent(/Hasta el|quedan/);
  });

  it("de una adjudicada antes de su fecha dice que ya no admite ofertas", () => {
    pintar({ estado: "ADJ", fecha_limite: "2026-08-30" });
    expect(screen.getByText("Ya no admite ofertas")).toBeInTheDocument();
  });

  describe("con la marca de plazo del endpoint", () => {
    const fila = (ref: string, extra: Partial<LicitacionPublica>): LicitacionPublica => ({
      ref,
      titulo: ref,
      expediente: ref,
      fuente: "placsp",
      ...extra,
    });
    const listar = (...licitaciones: LicitacionPublica[]) =>
      render(<ListadoLicitaciones licitaciones={licitaciones} jsonLdNombre="Hub" />);
    const grupos = () => screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);

    it("separa lo que admite ofertas de lo cerrado, y «Publicada» no se repite en lo primero", () => {
      listar(
        fila("Abierta", { estado: "PUB", fecha_limite: "2026-09-30", en_plazo: true }),
        fila("Vencida", { estado: "PUB", fecha_limite: "2026-03-03", en_plazo: false }),
      );

      expect(grupos()).toEqual(["En plazo", "Cerradas"]);
      expect(screen.getByRole("heading", { level: 3, name: "Abierta" })).toBeInTheDocument();
      expect(screen.getByRole("link", { name: /^Abierta/ })).not.toHaveTextContent("Publicada");
      expect(screen.getByRole("link", { name: /^Vencida/ })).toHaveTextContent("Publicada");
    });

    it("una publicada sin fecha límite no se da por cerrada", () => {
      listar(fila("Sin fecha", { estado: "PUB", en_plazo: false }));
      expect(grupos()).toEqual(["Cerradas o sin plazo publicado"]);
    });

    it("si a alguna le falta la marca no hay grupos", () => {
      listar(fila("Una", { en_plazo: true }), fila("Otra", {}));
      expect(grupos()).toEqual(["Una", "Otra"]);
    });
  });

  it("omite el chip de plazo cuando el anuncio no trae fecha límite", () => {
    pintar();
    expect(screen.queryByText(/Hasta el|Plazo cerrado/)).not.toBeInTheDocument();
  });
});
