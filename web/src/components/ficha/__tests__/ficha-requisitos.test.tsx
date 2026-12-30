/**
 * Los mismos apartados en toda ficha, venga de la fuente que venga: lo del
 * anuncio, lo extraído del pliego si el anuncio no lo trae, o qué falta. Nunca
 * un apartado que desaparece en silencio ni una ausencia afirmada sin saberla.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { LicitacionDetail } from "@/lib/licitacion-detail";

const { fetchWithAuth } = vi.hoisted(() => ({ fetchWithAuth: vi.fn() }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
}));

import { FichaComoSeAdjudica } from "@/components/ficha/ficha-como-se-adjudica";
import { FichaRequisitos } from "@/components/ficha/ficha-requisitos";
import { FichaDescripcion } from "@/components/ficha/ficha-secciones";
import { ApiError } from "@/lib/api-client";

const UN_CONTRATO = "Un solo contrato, sin división en lotes.";
const FALTA_PLIEGO = "Sin datos del anuncio, y el pliego aún no se ha leído.";

const criterio = {
  orden: 1,
  padre_orden: null,
  descripcion: "Oferta económica",
  peso: 100,
  peso_pct: 100,
  es_precio: true,
  tipo_codigo: null,
  subtipo_codigo: null,
  nota: null,
};

const hecho = (extra: object) => ({ confidence: 0.9, evidence: [], ...extra });

function ficha(status: string, facts: object | null) {
  return {
    licitacion_id: "L",
    status,
    extraction_version: "1",
    facts,
    field_count: 1,
    evidence_count: 1,
    updated_at: "2026-12-01",
  };
}

function pintar(ui: React.ReactElement, respuestas: { oficiales?: unknown; pliego?: unknown; documentos?: unknown }) {
  fetchWithAuth.mockImplementation((url: string) => {
    const valor = url.includes("/condiciones-oficiales")
      ? respuestas.oficiales
      : url.endsWith("/documentos")
        ? respuestas.documentos
        : respuestas.pliego;
    if (valor === undefined) return new Promise(() => {});
    return valor instanceof Error ? Promise.reject(valor) : Promise.resolve(valor);
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, retryDelay: 1, gcTime: 0 } } });
  render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

const lic = (extra: Partial<LicitacionDetail> = {}) =>
  ({ id_externo: "L", titulo: "T", fuente: "placsp", lotes: [], descripcion: null, ...extra }) as LicitacionDetail;

const oficiales = (ambitos: object[]) => ({
  licitacion_id: "L",
  fuente: "placsp",
  url_publicacion: null,
  actualizado: null,
  ambitos,
});
const SIN_FICHA = new ApiError(404, "no hay ficha");

const apartado = async (nombre: string) => (await screen.findByRole("heading", { name: nombre })).closest("section")!;

afterEach(() => {
  cleanup();
  fetchWithAuth.mockReset();
});

describe("FichaRequisitos", () => {
  it("sin anuncio ni pliego enseña los cuatro apartados y qué falta", async () => {
    pintar(<FichaRequisitos licitacion={lic({ fuente: "placsp_agregadas" })} />, {
      oficiales: oficiales([]),
      pliego: SIN_FICHA,
    });
    expect(await screen.findAllByText(FALTA_PLIEGO)).toHaveLength(3);
    expect(screen.getAllByRole("heading").map((h) => h.textContent)).toEqual([
      "Lotes",
      "Criterios de adjudicación",
      "Garantías",
      "Solvencia",
    ]);
    expect(screen.getByText(UN_CONTRATO)).toBeInTheDocument();
  });

  it("rellena con el pliego lo que el anuncio no trae, y dice que sale de ahí", async () => {
    pintar(<FichaRequisitos licitacion={lic()} />, {
      oficiales: oficiales([]),
      pliego: ficha("needs_review", {
        award_criteria: [hecho({ name: "Memoria técnica", description: "Juicio de valor", weight_pct: 45 })],
        technical_solvency: [hecho({ description: "Tres servicios similares" })],
        economic_solvency: [hecho({ description: "Volumen anual de negocios", amount_eur: 67200 })],
      }),
    });
    const criterios = await apartado("Criterios de adjudicación");
    expect(await within(criterios).findByText("Memoria técnica")).toBeInTheDocument();
    expect(within(criterios).getByText("45%")).toBeInTheDocument();
    expect(within(criterios).getByText("Extraído del pliego")).toBeInTheDocument();
    const solvencia = await apartado("Solvencia");
    expect(within(solvencia).getByText("Tres servicios similares")).toBeInTheDocument();
    expect(within(solvencia).getByText(/67\.200\s€/)).toBeInTheDocument();
    const garantias = await apartado("Garantías");
    expect(within(garantias).getByText(/No localizado con certeza en el pliego\./)).toBeInTheDocument();
  });

  it("lo que no se localizó lleva al pliego vigente, y al técnico si no hay otro", async () => {
    const doc = (id: number, tipo: string, extra: object = {}) => ({
      id,
      tipo,
      uri: `https://placsp.example/${id}.pdf`,
      status: "extracted",
      ...extra,
    });
    pintar(<FichaRequisitos licitacion={lic()} />, {
      oficiales: oficiales([]),
      pliego: ficha("extracted", { award_criteria: [hecho({ name: "Precio", description: "x" })] }),
      documentos: {
        items: [
          doc(1, "legal", { retirado_at: "2026-12-01" }),
          doc(2, "legal", { uri: "javascript:alert(1)" }),
          doc(3, "technical"),
        ],
      },
    });
    const garantias = await apartado("Garantías");
    expect(await within(garantias).findByRole("link", { name: /Abrir el pliego técnico/ })).toHaveAttribute(
      "href",
      "https://placsp.example/3.pdf",
    );
    expect(within(await apartado("Criterios de adjudicación")).queryByRole("link")).not.toBeInTheDocument();
  });

  it("lo que trae el anuncio manda: del pliego solo sale lo que falta", async () => {
    pintar(<FichaRequisitos licitacion={lic()} />, {
      oficiales: oficiales([
        { lote_numero: null, lote_titulo: null, criterios: [criterio], garantias: [], solvencia: [] },
      ]),
      pliego: ficha("extracted", { award_criteria: [hecho({ name: "Precio según el pliego", description: "x" })] }),
    });
    expect(await screen.findAllByText("Sin datos del anuncio. No localizado con certeza en el pliego.")).toHaveLength(
      2,
    );
    expect(screen.getByText("Oferta económica")).toBeInTheDocument();
    expect(screen.queryByText("Precio según el pliego")).not.toBeInTheDocument();
  });

  it("si falla la consulta del pliego no afirma que falte por extraer", async () => {
    pintar(<FichaRequisitos licitacion={lic()} />, { oficiales: oficiales([]), pliego: new ApiError(400, "caída") });
    expect(
      await screen.findAllByText("Sin datos del anuncio. No se pudo consultar lo extraído del pliego.", undefined, {
        timeout: 4000,
      }),
    ).toHaveLength(3);
  });

  it("si la última lectura del pliego falló, lo dice", async () => {
    pintar(<FichaRequisitos licitacion={lic()} />, { oficiales: oficiales([]), pliego: ficha("failed", null) });
    expect(await screen.findAllByText("Sin datos del anuncio. La última lectura del pliego falló.")).toHaveLength(3);
  });

  it("si el pliego divide en lotes lo que el anuncio no, enseña los del pliego, también sin número", async () => {
    pintar(<FichaRequisitos licitacion={lic({ fuente: "bulk_202612" })} />, {
      oficiales: oficiales([]),
      pliego: ficha("extracted", {
        lots: [
          hecho({ lot_number: "1", name: "Soporte", description: "x" }),
          hecho({ lot_number: null, name: "Licencias", description: "x" }),
        ],
      }),
    });
    const lotes = await apartado("Lotes");
    expect(await within(lotes).findByText("Lote 1")).toBeInTheDocument();
    expect(within(lotes).getByText("Licencias")).toBeInTheDocument();
    expect(within(lotes).getByText("Extraído del pliego")).toBeInTheDocument();
    expect(within(lotes).getAllByText(/^Lote /)).toHaveLength(1);
    expect(screen.queryByText(UN_CONTRATO)).not.toBeInTheDocument();
  });

  it("un único lote en el pliego no contradice al anuncio", async () => {
    pintar(<FichaRequisitos licitacion={lic()} />, {
      oficiales: oficiales([]),
      pliego: ficha("extracted", { lots: [hecho({ lot_number: null, name: "Objeto", description: "x" })] }),
    });
    expect(await screen.findByText(UN_CONTRATO)).toBeInTheDocument();
  });

  it.each([
    ["pscp", null],
    ["ted", null],
    ["placsp_watched_company_awards", null],
    ["placsp_watched_company_awards_bulk_202612", null],
    [null, null],
  ])("no dice que sea un solo contrato si los lotes de %s no se han leído", async (fuente, procedimiento) => {
    pintar(<FichaRequisitos licitacion={lic({ fuente, procedimiento })} />, {
      oficiales: oficiales([]),
      pliego: ficha("extracted", { lots: [hecho({ lot_number: "1", name: "Soporte", description: "Soporte" })] }),
    });
    const lotes = await apartado("Lotes");
    expect(await within(lotes).findByText("Soporte")).toBeInTheDocument();
    expect(within(lotes).getByText("Extraído del pliego")).toBeInTheDocument();
    expect(screen.queryByText(UN_CONTRATO)).not.toBeInTheDocument();
  });

  it("un anuncio de la PSCP con condiciones y sin lotes sí es un solo contrato", async () => {
    const propias = oficiales([
      { lote_numero: null, lote_titulo: null, criterios: [criterio], garantias: [], solvencia: [] },
    ]);
    pintar(<FichaRequisitos licitacion={lic({ fuente: "pscp" })} />, {
      oficiales: { ...propias, fuente: "pscp" },
      pliego: SIN_FICHA,
    });
    expect(await screen.findByText(UN_CONTRATO)).toBeInTheDocument();
  });

  it("un aviso TED ya leído sin lotes sí es un solo contrato", async () => {
    pintar(<FichaRequisitos licitacion={lic({ fuente: "ted", procedimiento: "1" })} />, {
      oficiales: oficiales([]),
      pliego: SIN_FICHA,
    });
    expect(await screen.findByText(UN_CONTRATO)).toBeInTheDocument();
  });
});

describe("FichaComoSeAdjudica", () => {
  it.each([
    ["sin nada", oficiales([]), SIN_FICHA, FALTA_PLIEGO],
    [
      "con criterios solo en el pliego",
      oficiales([]),
      ficha("extracted", { award_criteria: [hecho({ name: "Precio", description: "x", weight_pct: 100 })] }),
      "Sin criterios del anuncio. Los extraídos del pliego están en Requisitos.",
    ],
    [
      "con criterios sin escala",
      oficiales([
        { lote_numero: null, criterios: [{ ...criterio, peso: 7, peso_pct: null }], garantias: [], solvencia: [] },
      ]),
      SIN_FICHA,
      "El anuncio trae los criterios sin un peso sobre 100. Están en Requisitos.",
    ],
    ["si falla la lectura", new Error("caída"), SIN_FICHA, "No se pudo leer la publicación oficial."],
  ])("%s dice por qué no hay reparto", async (_caso, oficial, pliego, texto) => {
    pintar(<FichaComoSeAdjudica licitacionId="L" />, { oficiales: oficial, pliego });
    expect(within(await apartado("Cómo se adjudica")).queryByText("0%")).not.toBeInTheDocument();
    expect(await screen.findByText(texto)).toBeInTheDocument();
  });

  it("con la garantía en el expediente y los criterios en los lotes, resume el primer lote", async () => {
    const garantia = { tipo: "definitiva", porcentaje: 5, importe: null, descripcion: null };
    pintar(<FichaComoSeAdjudica licitacionId="L" />, {
      oficiales: oficiales([
        { lote_numero: null, criterios: [], garantias: [garantia], solvencia: [] },
        { lote_numero: "1", criterios: [criterio], garantias: [], solvencia: [] },
      ]),
      pliego: SIN_FICHA,
    });
    const reparto = await apartado("Cómo se adjudica el lote 1");
    expect(within(reparto).getByText("100%")).toBeInTheDocument();
  });

  it("mientras carga no afirma nada", () => {
    pintar(<FichaComoSeAdjudica licitacionId="L" />, {});
    expect(screen.getByRole("heading", { name: "Cómo se adjudica" })).toBeInTheDocument();
    expect(screen.queryByText(/anuncio|publicación/)).not.toBeInTheDocument();
  });
});

it("la descripción no desaparece cuando la fuente solo da el título", () => {
  render(<FichaDescripcion licitacion={lic({ fuente: "pscp" })} />);
  expect(screen.getByRole("heading", { name: "Descripción" })).toBeInTheDocument();
  expect(screen.getByText("Sin descripción aparte del título.")).toBeInTheDocument();
});
