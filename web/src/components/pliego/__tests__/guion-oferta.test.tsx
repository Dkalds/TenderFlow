/**
 * F2.6 — guion de la oferta técnica: no se genera al montar (cuesta presupuesto
 * de LLM), un punto sin cita se ve marcado y el Markdown cita documento y
 * página, no el texto citado, igual que el export del backend.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen } from "@testing-library/react";

vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento: vi.fn(),
}));

vi.mock("@/lib/export", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/export")>()),
  descargarBlob: vi.fn(),
}));

import { registrarEvento } from "@/lib/analytics";
import { descargarBlob } from "@/lib/export";
import { toast } from "@/lib/toast";
import { GuionOfertaPanel } from "@/components/pliego/guion-oferta";
import { guionAMarkdown, type GuionOferta } from "@/hooks/use-guion-oferta";
import { useOrganizationStore } from "@/lib/organization-store";
import { TIPO_IA_APAGADA } from "@/lib/query-feedback";
import { callMethod, callUrl } from "@/test/respuesta-api";
import { fetchPorRuta, renderConQuery } from "./pliego-render";

const CRITERIO: NonNullable<GuionOferta["criterios"]>[number] = {
  criterio: "Metodología",
  peso_pct: 30,
  puntos: [
    {
      texto: "Plan de migración por fases.",
      sin_base: false,
      evidencia: [{ documento_id: 7, page_number: 4, quote: "migración", ocr: false }],
    },
    { texto: "Oficina de proyecto con PMO propia.", sin_base: true, evidencia: [] },
  ],
};
const GUION: GuionOferta = {
  licitacion_id: "LIC-1",
  firma: "abc",
  sin_guion: null,
  citas_organizacion_fallidas: false,
  criterios: [CRITERIO],
};
const PROPIA = {
  attachment_id: 11,
  filename: "Memoria técnica.pdf",
  page_number: 12,
  cita: "La migración se organiza en tres oleadas de carga.",
  pursuit_id: 42,
  licitacion_id: "EXP-9",
  licitacion_titulo: "Migración del ERP provincial",
};

const fichaCon = (criterios: object[]) => ({
  licitacion_id: "LIC-1",
  status: "extracted",
  field_count: criterios.length,
  facts: { award_criteria: criterios.map((c) => ({ confidence: 0.9, evidence: [], ...c })) },
});

/** Monta el panel con las rutas del caso delante de las de siempre. */
function montar(...rutas: Parameters<typeof fetchPorRuta>) {
  const fetch = fetchPorRuta(
    ...rutas,
    [/\/guion(\?|$)/, GUION],
    [
      /documentos$/,
      {
        id_externo: "LIC-1",
        items: [{ id: 7, tipo: "legal", uri: "u", status: "extracted", filename: "PPT.pdf" }],
      },
    ],
    [/ficha-pliego$/, fichaCon([{ name: "Metodología", description: "x", weight_pct: 30 }])],
  );
  renderConQuery(<GuionOfertaPanel licitacionId="LIC-1" />);
  return { peticiones: (ruta: RegExp) => fetch.mock.calls.filter((c) => ruta.test(callUrl(c))) };
}

/** Lo mismo, con el guion ya pedido. */
function generar(...rutas: Parameters<typeof fetchPorRuta>) {
  const montado = montar(...rutas);
  fireEvent.click(screen.getByRole("button", { name: "Generar guion" }));
  return montado;
}

const descargar = async (boton: string) => fireEvent.click(await screen.findByRole("button", { name: boton }));

afterEach(() => useOrganizationStore.setState({ activeOrganizationId: null }));

describe("GuionOfertaPanel", () => {
  it("no genera nada hasta que se pide, y antes enseña qué va a cubrir", async () => {
    const { peticiones } = montar();
    expect(await screen.findByText("El criterio que cubre")).toBeInTheDocument();
    expect(screen.getByText("Metodología").closest("li")).toHaveTextContent("30%");
    expect(screen.getByRole("button", { name: "Generar guion" })).toBeInTheDocument();
    expect(peticiones(/\/guion/)).toHaveLength(0);
  });

  it("sin el pliego extraído ofrece extraerlo, no generar un guion que saldría vacío", async () => {
    montar([/ficha-pliego$/, { detail: "sin ficha" }, 404]);
    expect(await screen.findByRole("button", { name: "Extraer pliego" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Generar guion" })).not.toBeInTheDocument();
  });

  it("si el pliego no deja claros los criterios, lo dice en vez de ofrecer el botón", async () => {
    montar([/ficha-pliego$/, fichaCon([])]);
    expect(await screen.findByText(/no se han localizado con certeza los criterios/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Generar guion" })).not.toBeInTheDocument();
  });

  it("genera con POST, marca los puntos sin base y cuenta el uso por tramos", async () => {
    const { peticiones } = generar();

    expect(await screen.findByText("Plan de migración por fases.")).toBeInTheDocument();
    expect(callMethod(peticiones(/\/guion$/)[0])).toBe("POST");
    expect(screen.getByText("Sin base en el pliego")).toBeInTheDocument();
    expect(registrarEvento).toHaveBeenCalledWith("guion_generado", { criterios: "1-3" });
  });

  it("una cita del guion abre la página del pliego", async () => {
    generar([/paginas\/4/, { documento_id: 7, page_number: 4, texto: "Texto de la página cuatro.", total_paginas: 9 }]);
    fireEvent.click(await screen.findByRole("button", { name: "PPT.pdf · p. 4" }));

    expect(await screen.findByText("Texto de la página cuatro.")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toHaveTextContent("PPT.pdf · página 4 de 9");
    // La cita del guion no trae offsets: se dice, en vez de fingir un resaltado.
    expect(screen.getByRole("dialog")).toHaveTextContent("La cita no guarda su posición");
  });

  it("enseña bajo cada criterio lo que la organización ya escribió, rotulado y aparte de los puntos", async () => {
    generar([/\/guion$/, { ...GUION, criterios: [{ ...CRITERIO, citas_organizacion: [PROPIA] }] }]);

    expect(await screen.findByText("De documentos de tu organización (1)")).toBeInTheDocument();
    expect(screen.getByText("Memoria técnica.pdf, p. 12")).toBeInTheDocument();
    expect(screen.getByText(PROPIA.cita)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Oportunidad: Migración del ERP provincial" })).toHaveAttribute(
      "href",
      "/oportunidades/42",
    );
  });

  it("si no se pudieron consultar los documentos propios, lo dice en vez de callar", async () => {
    generar([/\/guion$/, { ...GUION, citas_organizacion_fallidas: true }]);

    expect(await screen.findByText(/No se pudieron consultar los documentos de tu organización/)).toBeInTheDocument();
    expect(screen.queryByText(/De documentos de tu organización/)).not.toBeInTheDocument();
  });

  it("un pliego sin criterios dice por qué y no cuenta como uso", async () => {
    generar([/\/guion$/, { licitacion_id: "LIC-1", criterios: [], sin_guion: "El pliego no publica criterios." }]);

    expect(await screen.findByText("El pliego no publica criterios.")).toBeInTheDocument();
    expect(registrarEvento).not.toHaveBeenCalled();
  });

  it("el 429 dice que el presupuesto de IA se agotó", async () => {
    generar([/\/guion$/, { detail: "Tope mensual alcanzado" }, 429]);

    expect(await screen.findByRole("alert")).toHaveTextContent("Presupuesto de IA agotado: Tope mensual alcanzado");
  });

  it("con la IA apagada lo dice, y no habla de presupuesto", async () => {
    generar([/\/guion$/, { type: TIPO_IA_APAGADA, detail: "La IA está apagada por el administrador." }, 429]);

    const aviso = await screen.findByRole("alert");
    expect(aviso).toHaveTextContent("La IA está apagada por el administrador.");
    expect(aviso).not.toHaveTextContent("Presupuesto");
  });
});

describe("GuionOfertaPanel · descargas", () => {
  // La plantilla de la memoria en Word es CU-39.
  it.each([
    ["Descargar PDF", /\/guion\.pdf$/, "guion-oferta-LIC-1.pdf"],
    ["Plantilla en Word", /memoria\.docx$/, "memoria-tecnica-LIC-1.docx"],
  ])("«%s» baja con GET desde el guion ya generado, sin volver a generar", async (boton, ruta, fichero) => {
    const { peticiones } = generar([ruta, { ok: true }]);
    await descargar(boton);

    await vi.waitFor(() => expect(descargarBlob).toHaveBeenCalledWith(fichero, expect.anything(), "guion"));
    expect(callMethod(peticiones(ruta)[0])).toBe("GET");
    expect(peticiones(/\/guion$/)).toHaveLength(1);
  });

  it("pide el PDF con la misma organización que el guion", async () => {
    useOrganizationStore.setState({ activeOrganizationId: 9 });
    const { peticiones } = generar([/guion\.pdf/, { ok: true }]);
    await descargar("Descargar PDF");

    await vi.waitFor(() => expect(peticiones(/guion\.pdf\?organization_id=9$/)).toHaveLength(1));
    expect(peticiones(/\/guion\?organization_id=9$/)).toHaveLength(1);
  });

  it("un 404 explica que hay que volver a generarlo", async () => {
    const aviso = vi.spyOn(toast, "error").mockImplementation(() => "id");
    generar([/guion\.pdf$/, { detail: "No hay guion generado" }, 404]);
    await descargar("Descargar PDF");

    await vi.waitFor(() => expect(aviso).toHaveBeenCalled());
    expect(aviso.mock.calls[0][1]?.description).toMatch(/Vuelve a generarlo/);
  });
});

describe("guionAMarkdown", () => {
  it("es un esquema por criterio con referencias, no con el texto citado", () => {
    const md = guionAMarkdown(GUION, () => "PPT.pdf");
    expect(md).toContain("## Metodología (30 puntos)");
    expect(md).toContain("- Plan de migración por fases. _(PPT.pdf p. 4)_");
    expect(md).toContain("- Oficina de proyecto con PMO propia. _[sin base en el pliego]_");
    expect(md).not.toContain("migración»");
    expect(md).not.toContain("De tus documentos");
    expect(md).not.toContain("No se pudieron consultar");
  });

  it("si falló la búsqueda de citas propias, lo dice en vez de callarlo", () => {
    const md = guionAMarkdown({ ...GUION, citas_organizacion_fallidas: true }, () => "PPT.pdf");
    expect(md).toContain("No se pudieron consultar los documentos de tu organización");
  });

  it("lleva las citas de documentos propios con su extracto, fichero y página", () => {
    const sinPagina = { ...PROPIA, filename: "Notas.txt", page_number: null, cita: "Seis personas." };
    const citas_organizacion = [PROPIA, sinPagina];
    const md = guionAMarkdown({ ...GUION, criterios: [{ ...CRITERIO, citas_organizacion }] }, () => "PPT.pdf");
    expect(md).toContain("### De tus documentos");
    expect(md).toContain(`- «${PROPIA.cita}» _(Memoria técnica.pdf p. 12)_`);
    expect(md).toContain("- «Seis personas.» _(Notas.txt)_");
  });
});
