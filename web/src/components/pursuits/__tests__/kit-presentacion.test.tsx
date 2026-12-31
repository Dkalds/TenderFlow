import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

const h = vi.hoisted(() => ({
  kit: undefined as unknown,
  start: vi.fn(() => Promise.resolve()),
  running: false,
  puedeEscribir: true,
  biblioteca: [] as unknown[],
  adjuntos: [] as unknown[],
  adjuntar: vi.fn(),
  marcar: vi.fn(),
}));

vi.mock("@/hooks/use-pursuit-kit", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-pursuit-kit")>()),
  usePursuitKit: () => ({ data: h.kit, isPending: false, error: null, refetch: vi.fn() }),
  useMarcarKitItem: () => ({ isPending: false, mutate: h.marcar }),
  useAsignarKitItem: () => ({ isPending: false, mutate: vi.fn() }),
  registrarKitAbierto: vi.fn(),
}));
vi.mock("@/hooks/use-organization", () => ({
  useOrganizationMembers: () => ({ data: [] }),
  usePuedeEscribir: () => h.puedeEscribir,
}));
vi.mock("@/hooks/use-biblioteca", () => ({
  useBiblioteca: () => ({ data: h.biblioteca }),
  useAdjuntarDeBiblioteca: () => ({ isPending: false, mutate: h.adjuntar }),
}));
vi.mock("@/hooks/use-pursuit-adjuntos", () => ({ usePursuitAdjuntos: () => ({ data: h.adjuntos }) }));
vi.mock("@/hooks/use-tender-fact-sheet", () => ({
  useTenderFactSheetExtraction: () => ({ start: h.start, isStarting: false, running: h.running }),
}));

import { KitPresentacionPanel } from "@/components/pursuits/kit-presentacion";
import { conProveedores } from "@/test/proveedores";

function montar(items: object[], estado_ficha = "extraida") {
  h.kit = { licitacion_id: "LIC-1", sin_extraccion: items.length === 0, estado_ficha, items };
  render(<KitPresentacionPanel pursuitId={17} organizationId={21} />, { wrapper: conProveedores() });
}

afterEach(() => {
  h.running = false;
  h.puedeEscribir = true;
  h.biblioteca = [];
  h.adjuntos = [];
});

describe("KitPresentacionPanel — documento de la biblioteca (CU-45)", () => {
  const ISO = { id: 4, titulo: "ISO 27001", tipo: "certificado", estado: "caducado", sha256: "a", filename: "i.pdf" };
  const PEDIDO = { clave: "0:iso", nombre: "Certificado UNE-EN ISO/IEC 27001", sobre: "otro", listo: false };

  it("vuelve a pedir confirmación sobre la huella actual del documento rectificado", () => {
    const huella = "a".repeat(64);
    montar([{ ...PEDIDO, revisar: true, huella }]);
    expect(screen.getByText(/Revisar: confirma/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox"));
    expect(h.marcar).toHaveBeenCalledWith({ clave: "0:iso", huella, listo: true });
  });

  it("ofrece el que casa, avisa de que está caducado y añadirlo no marca nada como listo", () => {
    h.biblioteca = [ISO, { ...ISO, id: 5, titulo: "Seguro de responsabilidad civil" }];
    montar([PEDIDO]);

    expect(screen.getByText("ISO 27001")).toBeInTheDocument();
    expect(screen.getByText(/^Caducad/)).toBeInTheDocument();
    expect(screen.queryByText("Seguro de responsabilidad civil")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Añadir ISO 27001 a los adjuntos" }));
    expect(h.adjuntar.mock.calls[0]?.[0]).toBe(4);
    expect(h.marcar).not.toHaveBeenCalled();
  });

  it("si ya está entre los adjuntos lo dice en vez de ofrecerlo otra vez", () => {
    h.biblioteca = [ISO];
    h.adjuntos = [{ id: 1, sha256: "a" }];
    montar([PEDIDO]);

    expect(screen.getByText("Ya está en los adjuntos")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Añadir ISO/ })).not.toBeInTheDocument();
  });

  it.each([
    ["lo que ya está listo", true, true],
    ["quien solo lee", false, false],
  ])("no lo ofrece para %s", (_caso, listo, puedeEscribir) => {
    h.biblioteca = [ISO];
    h.puedeEscribir = puedeEscribir;
    montar([{ ...PEDIDO, listo }]);

    expect(screen.queryByText("ISO 27001")).not.toBeInTheDocument();
  });
});

describe("KitPresentacionPanel vacío", () => {
  it("sin ficha ofrece extraerla", () => {
    montar([], "sin_ficha");
    expect(screen.getByText("Aún no hay ficha del pliego")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Extraer ficha" }));
    expect(h.start).toHaveBeenCalledTimes(1);
  });

  it("con la extracción fallida ofrece reintentar", () => {
    montar([], "fallida");
    expect(screen.getByText("La última extracción de la ficha falló")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeEnabled();
  });

  it("mientras se extrae lo dice y no deja lanzar otra", () => {
    h.running = true;
    montar([], "sin_ficha");
    expect(screen.getByText("Extrayendo la ficha del pliego…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Extrayendo/ })).toBeDisabled();
  });

  it("con ficha y sin documentos no ofrece volver a extraer", () => {
    montar([]);
    expect(screen.getByText("La ficha del pliego no recoge documentos exigidos")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

it("enseña lo que dice el pliego de cada documento, con su condición", () => {
  const descripcion = "Garantía provisional, si el órgano de contratación la exige.";
  montar([{ clave: "0:garantia", nombre: "Garantía provisional", descripcion, sobre: "otro", listo: false }]);
  expect(screen.getByText(descripcion)).toBeInTheDocument();
});
