import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";

/**
 * CU-47 — «Qué cambió» en la ficha: el antes y el después con su página, lo que
 * no se pudo comparar con su motivo, y sin ruido cuando no hay nada que contar.
 */

import { CambiosPliego } from "@/components/pliego/cambios-pliego";
import type { CambioClausula, CambiosPliego as Datos, ComparacionDocumento } from "@/hooks/use-cambios-pliego";
import respuesta from "@/test/fixtures/licitacion-cambios-pliego.json";
import { fetchPorRuta, renderConQuery } from "./pliego-render";

/** Respuesta real de la API, validada contra el OpenAPI por el contrato de fixtures. */
const COMPARACION = (respuesta as Datos).comparaciones![0];
const { anterior: ANTERIOR, nueva: NUEVA } = COMPARACION;
const CAMBIO: CambioClausula = COMPARACION.cambios![0];

function comparacion(extra: Partial<ComparacionDocumento> = {}): ComparacionDocumento {
  return { ...COMPARACION, ...extra };
}

function pintar(datos: Partial<Datos>) {
  fetchPorRuta(
    [
      /cambios-pliego$/,
      {
        id_externo: "L-1",
        con_documentos: true,
        comparaciones: [],
        sin_sustituto: [],
        documentos_nuevos: [],
        cambios_anuncio: [],
        ...datos,
      },
    ],
    [/documentos\/1\/paginas\/12/, { documento_id: 1, page_number: 12, texto: "Página vieja", total_paginas: 30 }],
  );
  return renderConQuery(<CambiosPliego licitacionId="L-1" />);
}

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

describe("CambiosPliego", () => {
  it("enseña el antes y el después, marca lo que cambia y abre la página de cada versión", async () => {
    pintar({ comparaciones: [comparacion()] });

    expect(await screen.findByText("PCAP_rectificado.pdf")).toBeInTheDocument();
    expect(screen.getByText(/Sustituye a PCAP\.pdf .* 1 cambio en el texto/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Plazos" })).toBeInTheDocument();
    expect(screen.getByText("15").tagName).toBe("DEL");
    expect(screen.getByText("20").tagName).toBe("INS");

    fireEvent.click(screen.getByRole("button", { name: "Antes: abrir la página 12" }));
    const visor = await screen.findByRole("dialog");
    expect(await within(visor).findByText("Página vieja")).toBeInTheDocument();
  });

  it("enseña los primeros y ofrece el resto, y dice si la API recortó", async () => {
    const cambios = Array.from({ length: 11 }, () => CAMBIO);
    pintar({ comparaciones: [comparacion({ cambios, total_cambios: 250, comparado_hasta: 900 })] });

    expect(await screen.findAllByText("Modificada")).toHaveLength(8);
    fireEvent.click(screen.getByRole("button", { name: "Ver 3 más" }));
    expect(screen.getAllByText("Modificada")).toHaveLength(11);
    expect(screen.getByText("Se muestran los 11 primeros de 250.")).toBeInTheDocument();
    expect(screen.getByText(/comparado solo hasta la página 900/)).toBeInTheDocument();
  });

  it("dice por qué no se puede comparar, sin enseñar un diff", async () => {
    pintar({
      comparaciones: [comparacion({ estado: "no_comparable", motivo_nueva: "ocr", cambios: [] })],
    });
    expect(await screen.findByText(/No se pueden comparar: la nueva está escaneada/)).toBeInTheDocument();
    expect(screen.queryByText("Modificada")).toBeNull();
  });

  it("separa el documento que complementa, el retirado sin pareja y los datos del anuncio", async () => {
    pintar({
      documentos_nuevos: [{ ...NUEVA, id: 3, filename: "Nota.pdf", tipo: "additional" }],
      sin_sustituto: [{ documento: ANTERIOR, motivo: "ambiguo" }],
      cambios_anuncio: [
        {
          campo: "fecha_limite",
          antes: "2027-01-20T13:00:00+00:00",
          despues: "2027-01-25T13:00:00+00:00",
          detectado_at: "2026-12-10T08:00:00Z",
        },
      ],
    });
    expect(await screen.findByText("Nota.pdf")).toBeInTheDocument();
    expect(screen.getByText(/más de un documento que podría sustituirlo/)).toBeInTheDocument();
    expect(screen.getByText("20 ene 2027")).toBeInTheDocument();
    expect(screen.getByText("25 ene 2027")).toBeInTheDocument();
  });

  it("si solo se movió la hora, enseña la hora", async () => {
    pintar({
      cambios_anuncio: [
        {
          campo: "fecha_limite",
          antes: "2027-01-20T13:00:00+00:00",
          despues: "2027-01-20T22:30:00+00:00",
          detectado_at: "2026-12-10T08:00:00Z",
        },
      ],
    });
    const ahora = (await screen.findByText("ahora")).parentElement;
    expect(ahora?.textContent).toMatch(/:30/);
  });

  it("sin cambios lo dice en una línea; sin documentos no pinta nada", async () => {
    const { container, unmount } = pintar({});
    expect(await screen.findByText(/No se ha detectado ningún cambio/)).toBeInTheDocument();
    unmount();

    const vacio = pintar({ con_documentos: false });
    await waitFor(() => expect(vacio.container).toBeEmptyDOMElement());
    expect(container).toBeEmptyDOMElement();
  });

  it("al llegar desde el aviso lleva el bloque a la vista", async () => {
    window.location.hash = "#ficha-cambios";
    const aLaVista = vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(() => {});
    pintar({ comparaciones: [comparacion()] });
    await screen.findByText("PCAP_rectificado.pdf");
    expect(aLaVista).toHaveBeenCalled();
    aLaVista.mockRestore();
  });

  it("un fallo se dice en su sitio y deja reintentar", async () => {
    fetchPorRuta([/cambios-pliego$/, { detail: "no" }, 500]);
    renderConQuery(<CambiosPliego licitacionId="L-1" />);
    expect(await screen.findByText("No se pudo consultar qué cambió en el pliego")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Reintentar/ })).toBeInTheDocument();
  });
});
