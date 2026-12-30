import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";

const h = vi.hoisted(() => ({
  ficha: undefined as unknown,
  oficiales: undefined as unknown,
  votar: vi.fn(),
  paginaPedida: vi.fn(),
}));
vi.mock("@/hooks/use-condiciones-oficiales", () => ({ useCondicionesOficiales: () => ({ data: h.oficiales }) }));
vi.mock("@/hooks/use-tender-fact-sheet", () => ({
  useTenderFactSheet: () => ({ data: h.ficha }),
  useTenderFactSheetExtraction: () => ({}),
  useFactSheetDocumentos: () => ({
    data: { items: [{ id: 7, tipo: "legal", uri: "https://placsp.example/pcap.pdf", filename: "PCAP.pdf" }] },
  }),
}));
vi.mock("@/hooks/use-pagina-documento", () => ({
  usePaginaDocumento: (_id: string, solicitud: unknown) => {
    h.paginaPedida(solicitud);
    return {
      data: {
        documento_id: 7,
        page_number: 3,
        texto: "Cláusula 9. El precio tiene un peso del 55%. Resto.",
        total_paginas: 20,
        resaltado_inicio: 12,
        resaltado_fin: 44,
        filename: "PCAP.pdf",
      },
    };
  },
}));
// Su envío lo prueba `chat-thread.test.tsx`.
vi.mock("@/hooks/use-feedback", () => ({ useVotoAsistente: () => ({ mutate: h.votar }) }));

import { TenderFactSheetPanel } from "@/components/pursuits/tender-fact-sheet";

/** Un hecho extraído con su única cita, en el documento 7. */
const hecho = (page_number: number, quote: string, campos: Record<string, unknown>) => ({
  description: "Descripción",
  confidence: 0.86,
  evidence: [{ documento_id: 7, page_number, quote, start_offset: 0, end_offset: 30 }],
  ...campos,
});
const PRECIO = { name: "Precio", description: "Oferta económica", weight_pct: 55 };
const FICHA = {
  licitacion_id: "LIC-1",
  status: "extracted",
  field_count: 4,
  facts: {
    award_criteria: [hecho(3, "El precio tiene un peso del 55%.", PRECIO)],
    lots: [hecho(2, "Lote 1: implantación", { lot_number: "1", name: "Implantación SAP", amount_eur: 1200000 })],
    service_levels: [hecho(9, "disponibilidad del 99,9%", { name: "Disponibilidad", target: "99,9% mensual" })],
    certifications: [hecho(5, "certificado ISO 27001", { name: "ISO 27001", scope: "company" })],
  },
};
const OFICIALES = {
  licitacion_id: "LIC-1",
  fuente: "placsp",
  ambitos: [
    {
      criterios: [{ orden: 1, padre_orden: null, descripcion: "Oferta económica oficial", peso: 60, es_precio: true }],
      garantias: [],
      solvencia: [],
    },
  ],
};

const montar = (licitacionId = "LIC-1") => render(<TenderFactSheetPanel licitacionId={licitacionId} />);

beforeEach(() => {
  h.ficha = FICHA;
  h.oficiales = undefined;
});

describe("TenderFactSheetPanel", () => {
  it("cada familia con sus datos, la confianza en palabras y una cita que enlaza la página del documento", () => {
    montar();
    for (const texto of [
      "Criterios de adjudicación",
      "Precio",
      "Lotes",
      "Implantación SAP",
      "Lote 1",
      "Niveles de servicio (ANS/SLA)",
      "Objetivo 99,9% mensual",
      "Certificaciones",
      "ISO 27001",
      "Empresa",
    ]) {
      expect(screen.getByText(texto)).toBeInTheDocument();
    }
    expect(screen.getAllByText(/Confianza alta · 86%/)).toHaveLength(4);
    expect(screen.getAllByText(/1 cita verificable/)).toHaveLength(4);
    expect(screen.getAllByRole("link", { name: /PCAP\.pdf · página/ })[0]).toHaveAttribute(
      "href",
      expect.stringContaining("#page="),
    );
    // La ficha es de la propia licitación y no hay condiciones oficiales: no hay procedencia que explicar.
    expect(screen.queryByText(/expediente original/)).not.toBeInTheDocument();
    expect(screen.queryByText("Publicación oficial (PLACSP)")).not.toBeInTheDocument();
    expect(screen.queryByText("Extraído del pliego")).not.toBeInTheDocument();
  });

  it("una cita abre su página con el fragmento resaltado", () => {
    montar();
    // La primera cita pintada es la del lote; la segunda, la del criterio «Precio».
    fireEvent.click(screen.getAllByRole("button", { name: "Ver la cita en su página" })[1]);

    expect(h.paginaPedida).toHaveBeenLastCalledWith({ documentoId: 7, pagina: 3, inicio: 0, fin: 30 });
    const visor = screen.getByRole("dialog");
    expect(visor).toHaveTextContent("PCAP.pdf · página 3 de 20");
    expect(visor.querySelector("mark")).toHaveTextContent("El precio tiene un peso del 55%.");
  });

  it("en una republicación dice de qué expediente salen los pliegos, y el voto lleva ese", () => {
    // La API sirve la ficha de la canónica (LIC-1) a quien la pide desde el anuncio TED.
    montar("ted:657574-2026");
    expect(screen.getByRole("note")).toHaveTextContent("Pliegos del expediente original LIC-1");
    fireEvent.click(screen.getByRole("button", { name: "Respuesta no útil" }));
    expect(h.votar).toHaveBeenCalledWith(expect.objectContaining({ modo: "ficha", licitacion_id: "LIC-1" }));
  });

  it("enseña primero la publicación oficial y después lo extraído del pliego, separados", () => {
    h.oficiales = OFICIALES;
    montar();

    const oficial = screen.getByText("Publicación oficial (PLACSP)");
    const pliego = screen.getByText("Extraído del pliego");
    expect(screen.getByText("Oferta económica oficial")).toBeInTheDocument();
    expect(screen.getByText("Oferta económica")).toBeInTheDocument();
    expect(oficial.compareDocumentPosition(pliego) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("lo que no se localizó se dice una vez, con el pliego a mano, y sin contar lo que trae el anuncio", () => {
    const [ambito] = OFICIALES.ambitos;
    h.oficiales = { ...OFICIALES, ambitos: [{ ...ambito, garantias: [{ orden: 1, porcentaje: 5 }] }] };
    // También donde el anuncio se enseña en otra sección.
    render(<TenderFactSheetPanel licitacionId="LIC-1" conCondiciones={false} />);

    const seccion = screen.getByRole("heading", { name: "No localizado con certeza en el pliego" }).closest("section")!;
    expect(seccion).toHaveTextContent(/Solvencia técnica · Solvencia económica · Penalizaciones/);
    expect(seccion).not.toHaveTextContent(/Garantías|Lotes|Criterios/);
    expect(within(seccion).getByRole("link", { name: /Abrir el pliego administrativo/ })).toHaveAttribute(
      "href",
      "https://placsp.example/pcap.pdf",
    );
    expect(screen.queryByText("Oferta económica oficial")).not.toBeInTheDocument();
  });

  it("nunca pide revisar la ficha, tampoco si la API trajera el estado antiguo", () => {
    h.ficha = { ...FICHA, status: "needs_review" };
    montar();
    expect(screen.getByText("Verificada")).toBeInTheDocument();
    expect(screen.queryByText(/revisar/i)).not.toBeInTheDocument();
  });

  it("una ficha sin ningún hecho no se da por verificada", () => {
    h.ficha = { ...FICHA, field_count: 0 };
    montar();
    expect(screen.queryByText("Verificada")).not.toBeInTheDocument();
  });

  it("sin ficha del pliego, la publicación oficial se ve igual y la extracción se ofrece aparte", () => {
    h.oficiales = OFICIALES;
    h.ficha = undefined;
    montar();

    expect(screen.getByText("Oferta económica oficial")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Extraer ficha" })).toBeInTheDocument();
  });
});
