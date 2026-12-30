/**
 * F2.5 — visor de página con la cita resaltada. Lo marcado es lo que dicen los
 * offsets **relativos** que da la API; unos que no sirven pintan la página
 * entera con aviso.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen } from "@testing-library/react";
import { callUrl } from "@/hooks/__tests__/fetch-call";
import { PaginaPliegoDialog, trocearResaltado } from "@/components/pliego/pagina-pliego-dialog";
import type { EvidenceRef } from "@/lib/api-types";
import { fetchPorRuta, renderConQuery } from "./pliego-render";

const { registrarEvento } = vi.hoisted(() => ({ registrarEvento: vi.fn() }));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento,
}));

const CITA = {
  documento_id: 7,
  page_number: 3,
  quote: "peso del 55 %",
  start_offset: 5010,
  end_offset: 5023,
  ocr: false,
};

const PAGINA = {
  documento_id: 7,
  page_number: 3,
  texto: "El precio tendrá un peso del 55 % sobre el total.",
  total_paginas: 12,
  resaltado_inicio: 20,
  resaltado_fin: 33,
  resaltado_omitido: null,
  filename: "PCAP.pdf",
  uri: "https://placsp.example/pcap.pdf",
};
const SIN_RESALTAR = { resaltado_inicio: null, resaltado_fin: null };

/** Abre el visor en `cita`; la página 3 responde `pagina`, y la 4, un texto sin cita. */
function abrir(cita: EvidenceRef | null = CITA, pagina: object = PAGINA, status?: number) {
  const fetch = fetchPorRuta(
    [/paginas\/4/, { ...PAGINA, ...SIN_RESALTAR, page_number: 4, texto: "Otra." }],
    [/paginas\/3/, pagina, status],
  );
  renderConQuery(<PaginaPliegoDialog licitacionId="LIC/1" cita={cita} onClose={() => {}} />);
  return { urls: () => fetch.mock.calls.map((c) => callUrl(c)) };
}

afterEach(() => {
  vi.unstubAllGlobals();
  registrarEvento.mockReset();
});

describe("trocearResaltado", () => {
  it("parte el texto por los índices de la página", () => {
    expect(trocearResaltado("abcdef", 2, 4)).toEqual({ antes: "ab", cita: "cd", despues: "ef" });
  });

  it.each([
    ["sin índices", null, null],
    ["invertidos", 4, 2],
    ["vacíos", 3, 3],
    ["fuera del texto", 2, 99],
  ])("con índices %s no marca nada", (_caso, inicio, fin) => {
    expect(trocearResaltado("abcdef", inicio, fin)).toBeNull();
  });
});

describe("PaginaPliegoDialog", () => {
  it("resalta la cita, pide los offsets absolutos y enlaza al original por la página", async () => {
    const { urls } = abrir();

    expect((await screen.findByText("peso del 55 %")).tagName).toBe("MARK");
    expect(screen.getByText(/PCAP\.pdf · página 3 de 12/)).toBeInTheDocument();
    expect(urls()[0]).toBe("/api/v1/licitaciones/LIC%2F1/documentos/7/paginas/3?inicio=5010&fin=5023");
    expect(screen.getByRole("link", { name: /Abrir el documento original/ })).toHaveAttribute(
      "href",
      "https://placsp.example/pcap.pdf#page=3",
    );
  });

  it("al pasar de página ya no pide resaltado, ofrece volver a la cita y no la mide dos veces", async () => {
    window.history.replaceState(null, "", "/oportunidades/12");
    const { urls } = abrir();
    await screen.findByText("peso del 55 %");

    fireEvent.click(screen.getByRole("button", { name: /Página siguiente/ }));
    await screen.findByText("Otra.");

    expect(urls().at(-1)).toBe("/api/v1/licitaciones/LIC%2F1/documentos/7/paginas/4");
    expect(screen.getByRole("button", { name: "Volver a la cita" })).toBeInTheDocument();
    expect(screen.queryByText(/sin resaltar/)).not.toBeInTheDocument();
    expect(registrarEvento).toHaveBeenCalledTimes(1);
    expect(registrarEvento).toHaveBeenCalledWith("espacio_abierto", {
      espacio: "oportunidades",
      origen: "cita",
      evidencia_abierta: "si",
    });
  });

  it("con el diálogo cerrado no se mide nada", () => {
    abrir(null);
    expect(registrarEvento).not.toHaveBeenCalled();
  });

  it("con offsets inválidos enseña la página completa y dice por qué", async () => {
    abrir(CITA, { ...PAGINA, ...SIN_RESALTAR, resaltado_omitido: "offsets_fuera_de_rango" });

    expect(await screen.findByText(/no cae en esta página/)).toBeInTheDocument();
    expect(screen.getByText(/página completa sin resaltar/)).toBeInTheDocument();
    expect(document.querySelector("mark")).toBeNull();
    expect(screen.getByText(/El precio tendrá un peso/)).toBeInTheDocument();
  });

  it("sin cita que resaltar (un enlace a página) enseña la página sin aviso", async () => {
    // Es lo que abren las cifras de las puntuaciones del acta: una página, no un fragmento.
    const { urls } = abrir(
      { documento_id: 7, page_number: 3, quote: "", ocr: false },
      { ...PAGINA, ...SIN_RESALTAR, resaltado_omitido: "sin_offsets" },
    );

    expect(await screen.findByText(/El precio tendrá un peso/)).toBeInTheDocument();
    expect(screen.queryByText(/sin resaltar/)).not.toBeInTheDocument();
    expect(screen.queryByText(/no guarda su posición/)).not.toBeInTheDocument();
    expect(urls()[0]).toBe("/api/v1/licitaciones/LIC%2F1/documentos/7/paginas/3");
  });

  it("una página sin texto extraído lo dice, sin error genérico", async () => {
    abrir(CITA, { detail: "No hay texto" }, 404);
    expect(await screen.findByText("No hay texto extraído para esta página.")).toBeInTheDocument();
  });
});
