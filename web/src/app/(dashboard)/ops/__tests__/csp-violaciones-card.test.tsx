import { afterEach, describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";
import { CspViolacionesCard } from "../_components/observabilidad/csp-violaciones-card";
import { fallo, montarOps, pedidas } from "./montar-ops";

const GRUPO = {
  directiva: "frame-src",
  origen: "https://www.youtube.com",
  veces: 14,
  primera_vez: "2026-11-01T10:00:00+00:00",
  ultima_vez: "2026-11-08T09:30:00+00:00",
  documento_ejemplo: "https://app.example.test/licitaciones/abc",
};

afterEach(() => vi.unstubAllGlobals());

describe("CspViolacionesCard", () => {
  it("lista directiva, origen y veces de cada grupo", async () => {
    const fetchMock = montarOps(<CspViolacionesCard />, () => ({ dias: 30, items: [GRUPO] }));

    expect(await screen.findByText("frame-src")).toBeInTheDocument();
    expect(screen.getByText("https://www.youtube.com")).toBeInTheDocument();
    expect(screen.getByText("14")).toBeInTheDocument();
    expect(pedidas(fetchMock).some((url) => url.includes("/security/csp-violations"))).toBe(true);
  });

  it("sin bloqueos lo dice en vez de enseñar una tabla vacía", async () => {
    montarOps(<CspViolacionesCard />, () => ({ dias: 30, items: [] }));

    expect(await screen.findByText("Ningún bloqueo registrado")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("si la API falla lo dice en el panel", async () => {
    montarOps(<CspViolacionesCard />, fallo);

    expect(await screen.findByText("No se pudieron cargar los bloqueos de la política CSP")).toBeInTheDocument();
  });
});
