import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

/**
 * Un kit vacío dice por qué (sin ficha, extracción fallida o ficha sin
 * documentos) y, cuando se puede arreglar desde aquí, ofrece hacerlo.
 */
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

vi.mock("@/hooks/use-pursuit-kit", () => ({
  usePursuitKit: () => ({ data: h.kit, isPending: false, error: null, refetch: vi.fn() }),
  useMarcarKitItem: () => ({ isPending: false, mutate: h.marcar }),
  useAsignarKitItem: () => ({ isPending: false, mutate: vi.fn() }),
  registrarKitAbierto: vi.fn(),
  resumenKit: (kit?: { items?: Array<{ listo: boolean }> }) => ({
    listos: (kit?.items ?? []).filter((i) => i.listo).length,
    total: kit?.items?.length ?? 0,
  }),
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

function vacio(estado_ficha: string) {
  return { licitacion_id: "LIC-1", items: [], sin_extraccion: true, estado_ficha };
}

afterEach(() => {
  h.start.mockClear();
  h.adjuntar.mockClear();
  h.marcar.mockClear();
  h.running = false;
  h.puedeEscribir = true;
  h.biblioteca = [];
  h.adjuntos = [];
});

describe("KitPresentacionPanel — documento de la biblioteca (CU-45)", () => {
  const ISO = { id: 4, titulo: "ISO 27001", tipo: "certificado", estado: "caducado", sha256: "a", filename: "i.pdf" };
  const kitCon = (listo: boolean) => ({
    licitacion_id: "LIC-1",
    sin_extraccion: false,
    estado_ficha: "extraida",
    items: [{ clave: "0:iso", nombre: "Certificado UNE-EN ISO/IEC 27001", sobre: "otro", listo }],
  });

  it("vuelve a pedir confirmación sobre la huella actual del documento rectificado", () => {
    const kit = kitCon(false);
    const huella = "a".repeat(64);
    h.kit = { ...kit, items: [{ ...kit.items[0], revisar: true, huella }] };
    render(<KitPresentacionPanel pursuitId={17} organizationId={21} />);
    expect(screen.getByText(/Revisar: confirma/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox"));
    expect(h.marcar).toHaveBeenCalledWith({ clave: "0:iso", huella, listo: true });
  });

  it("ofrece el que casa, avisa de que está caducado y añadirlo no marca nada como listo", () => {
    h.kit = kitCon(false);
    h.biblioteca = [ISO, { ...ISO, id: 5, titulo: "Seguro de responsabilidad civil" }];
    render(<KitPresentacionPanel pursuitId={17} organizationId={21} />);

    expect(screen.getByText("ISO 27001")).toBeInTheDocument();
    expect(screen.getByText(/^Caducad/)).toBeInTheDocument();
    expect(screen.queryByText("Seguro de responsabilidad civil")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Añadir ISO 27001 a los adjuntos" }));
    expect(h.adjuntar.mock.calls[0]?.[0]).toBe(4);
    expect(h.marcar).not.toHaveBeenCalled();
  });

  it("si ya está entre los adjuntos lo dice en vez de ofrecerlo otra vez", () => {
    h.kit = kitCon(false);
    h.biblioteca = [ISO];
    h.adjuntos = [{ id: 1, sha256: "a" }];
    render(<KitPresentacionPanel pursuitId={17} organizationId={21} />);

    expect(screen.getByText("Ya está en los adjuntos")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Añadir ISO/ })).not.toBeInTheDocument();
  });

  it.each([
    ["lo que ya está listo", true, true],
    ["quien solo lee", false, false],
  ])("no lo ofrece para %s", (_caso, listo, puedeEscribir) => {
    h.kit = kitCon(listo);
    h.biblioteca = [ISO];
    h.puedeEscribir = puedeEscribir;
    render(<KitPresentacionPanel pursuitId={17} organizationId={21} />);

    expect(screen.queryByText("ISO 27001")).not.toBeInTheDocument();
  });
});

describe("KitPresentacionPanel vacío", () => {
  it("sin ficha ofrece extraerla", () => {
    h.kit = vacio("sin_ficha");
    render(<KitPresentacionPanel pursuitId={17} organizationId={21} />);

    expect(screen.getByText("Aún no hay ficha del pliego")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Extraer ficha" }));
    expect(h.start).toHaveBeenCalledTimes(1);
  });

  it("con la extracción fallida ofrece reintentar", () => {
    h.kit = vacio("fallida");
    render(<KitPresentacionPanel pursuitId={17} organizationId={21} />);

    expect(screen.getByText("La última extracción de la ficha falló")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeEnabled();
  });

  it("mientras se extrae lo dice y no deja lanzar otra", () => {
    h.kit = vacio("sin_ficha");
    h.running = true;
    render(<KitPresentacionPanel pursuitId={17} organizationId={21} />);

    expect(screen.getByText("Extrayendo la ficha del pliego…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Extrayendo/ })).toBeDisabled();
  });

  it("con ficha y sin documentos no ofrece volver a extraer", () => {
    h.kit = vacio("extraida");
    render(<KitPresentacionPanel pursuitId={17} organizationId={21} />);

    expect(screen.getByText("La ficha del pliego no recoge documentos exigidos")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("KitPresentacionPanel con documentos", () => {
  it("enseña lo que dice el pliego de cada documento, con su condición", () => {
    h.kit = {
      licitacion_id: "LIC-1",
      sin_extraccion: false,
      estado_ficha: "extraida",
      items: [
        {
          clave: "0:garantia-provisional",
          nombre: "Garantía provisional",
          descripcion: "Garantía provisional, si el órgano de contratación la exige.",
          sobre: "otro",
          listo: false,
        },
      ],
    };
    render(<KitPresentacionPanel pursuitId={17} organizationId={21} />);

    expect(screen.getByText("Garantía provisional, si el órgano de contratación la exige.")).toBeInTheDocument();
  });
});
