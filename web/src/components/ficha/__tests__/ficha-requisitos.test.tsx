/**
 * Los mismos apartados en toda ficha, venga de la fuente que venga: lo del
 * anuncio, lo extraído del pliego, o qué falta. Nunca un apartado que
 * desaparece en silencio ni una ausencia afirmada sin saberla, y las dos
 * fuentes nunca en la misma lista.
 */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient } from "@tanstack/react-query";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { conProveedores } from "@/test/proveedores";

const { fetchWithAuth, votar } = vi.hoisted(() => ({ fetchWithAuth: vi.fn(), votar: vi.fn() }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
}));
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 7,
  organizacionResuelta: () => true,
}));
// Su envío lo prueba `chat-thread.test.tsx`.
vi.mock("@/hooks/use-feedback", () => ({ useVotoAsistente: () => ({ mutate: votar }) }));

import { FichaRequisitos } from "@/components/ficha/ficha-requisitos";
import { FichaDescripcion } from "@/components/ficha/ficha-secciones";
import { ApiError } from "@/lib/api-client";

const UN_CONTRATO = "Un solo contrato, sin división en lotes.";
const FALTA_PLIEGO = "Sin datos del anuncio, y el pliego aún no se ha leído.";
const NO_LOCALIZADO = "Sin datos del anuncio. No localizado con certeza en el pliego.";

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

const ficha = (status: string, facts: object | null, extra: object = {}) => ({
  licitacion_id: "L",
  status,
  extraction_version: "1",
  facts,
  field_count: 1,
  evidence_count: 1,
  updated_at: "2026-12-01",
  ...extra,
});

interface Respuestas {
  oficiales?: unknown;
  pliego?: unknown;
  documentos?: unknown;
  checklist?: unknown;
  pagina?: unknown;
}

/** Sin respuesta, la petición queda pendiente. */
function pintar(ui: React.ReactElement, respuestas: Respuestas) {
  fetchWithAuth.mockReset().mockImplementation((url: string) => {
    const rutas: [string, unknown][] = [
      ["/condiciones-oficiales", respuestas.oficiales],
      ["/paginas/", respuestas.pagina],
      ["/documentos", respuestas.documentos],
      ["/checklist", respuestas.checklist],
      ["/ficha-pliego", respuestas.pliego],
    ];
    const valor = rutas.find(([ruta]) => url.includes(ruta))?.[1];
    if (valor === undefined) return new Promise(() => {});
    return valor instanceof Error ? Promise.reject(valor) : Promise.resolve(valor);
  });
  // El hook de la ficha reintenta lo que no sea un 404: sin espera entre intentos.
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryDelay: 1, gcTime: 0 } } });
  return render(ui, { wrapper: conProveedores(client) });
}

const lic = (extra: Partial<LicitacionDetail> = {}) =>
  ({ id_externo: "L", titulo: "T", fuente: "placsp", lotes: [], descripcion: null, ...extra }) as LicitacionDetail;

const ambito = (extra: object) => ({ lote_numero: null, criterios: [], garantias: [], solvencia: [], ...extra });
const oficiales = (...ambitos: object[]) => ({
  licitacion_id: "L",
  fuente: "placsp",
  url_publicacion: null,
  actualizado: null,
  ambitos,
});
const SIN_FICHA = new ApiError(404, "no hay ficha");

const apartado = async (nombre: string) => (await screen.findByRole("heading", { name: nombre })).closest("section")!;

const pintarRequisitos = (pliego: unknown, extra: Partial<LicitacionDetail> = {}, oficial: object = oficiales()) =>
  pintar(<FichaRequisitos licitacion={lic(extra)} />, { oficiales: oficial, pliego });

describe("FichaRequisitos", () => {
  it("sin anuncio ni pliego enseña los apartados de siempre y qué falta", async () => {
    pintarRequisitos(SIN_FICHA, { fuente: "placsp_agregadas" });
    expect(await screen.findAllByText(FALTA_PLIEGO)).toHaveLength(3);
    expect(screen.getAllByRole("heading").map((h) => h.textContent)).toEqual([
      "Lotes",
      "Con qué se gana",
      "Criterios de adjudicación",
      "Para presentarte",
      "Solvencia",
      "Garantías",
    ]);
    expect(screen.getByText(UN_CONTRATO)).toBeInTheDocument();
  });

  it("rellena con el pliego lo que el anuncio no trae, y dice que sale de ahí", async () => {
    pintarRequisitos(
      ficha("needs_review", {
        award_criteria: [hecho({ name: "Memoria técnica", description: "Juicio de valor", weight_pct: 45 })],
        technical_solvency: [hecho({ description: "Tres servicios similares" })],
        economic_solvency: [hecho({ description: "Volumen anual de negocios", amount_eur: 67200 })],
      }),
    );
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

  it("con las dos fuentes, cada una va en su lista y con su nombre", async () => {
    pintarRequisitos(
      ficha("extracted", {
        award_criteria: [hecho({ name: "Precio según el pliego", description: "x" })],
        guarantees: [hecho({ description: "Garantía provisional del 3 %" })],
      }),
      {},
      oficiales(ambito({ criterios: [criterio], garantias: [{ orden: 1, porcentaje: 5 }] })),
    );
    const garantias = await apartado("Garantías");
    await within(garantias).findByText("Garantía provisional del 3 %");
    expect(within(garantias).getAllByRole("list")).toHaveLength(2);
    expect(within(garantias).getByText("Del anuncio")).toBeInTheDocument();
    expect(within(garantias).getByText("Extraído del pliego")).toBeInTheDocument();
    expect(within(garantias).getByText("5%")).toBeInTheDocument();

    // Los del pliego repiten casi siempre los del anuncio: van plegados.
    const criterios = await apartado("Criterios de adjudicación");
    expect(within(criterios).getByText("Oferta económica")).toBeVisible();
    const plegado = within(criterios).getByText("Precio según el pliego").closest("details");
    expect(plegado).not.toHaveAttribute("open");
    expect(within(await apartado("Solvencia")).getByText(NO_LOCALIZADO)).toBeInTheDocument();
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
      oficiales: oficiales(),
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
    // Lo que solo sale del pliego no pinta un apartado vacío: se dice una vez, al pie.
    expect(screen.getByText(/^No localizado con certeza en el pliego: Certificaciones · /)).toHaveTextContent(
      /Penalizaciones/,
    );
    expect(screen.queryByRole("heading", { name: "Certificaciones" })).not.toBeInTheDocument();
  });

  it.each([
    [
      "si falla la consulta del pliego no afirma que falte por extraer",
      new ApiError(400, "caída"),
      "Sin datos del anuncio. No se pudo consultar lo extraído del pliego.",
    ],
    [
      "si la última lectura del pliego falló, lo dice",
      ficha("failed", null),
      "Sin datos del anuncio. La última lectura del pliego falló.",
    ],
  ])("%s", async (_caso, pliego, texto) => {
    pintarRequisitos(pliego);
    expect(await screen.findAllByText(texto, undefined, { timeout: 4000 })).toHaveLength(3);
  });

  it("una lista larga se recorta y se despliega entera", async () => {
    const roles = ["Jefe de proyecto", "Arquitecto", "Analista", "Consultor", "Formador"];
    pintarRequisitos(
      ficha("extracted", {
        team_requirements: roles.map((role) => hecho({ role, description: role, quantity: 1, minimum_years: 5 })),
      }),
    );
    const equipo = await apartado("Equipo requerido");
    expect(within(equipo).getAllByText("1 persona · 5 años de experiencia")).toHaveLength(3);
    fireEvent.click(within(equipo).getByRole("button", { name: "Ver 2 más" }));
    expect(within(equipo).getByText("Formador")).toBeInTheDocument();
  });

  it("si no se pudo leer el anuncio, lo que tampoco trae el pliego se dice al pie", async () => {
    pintar(<FichaRequisitos licitacion={lic()} />, {
      oficiales: new ApiError(400, "caída"),
      pliego: ficha("extracted", { guarantees: [hecho({ description: "Garantía definitiva del 5 %" })] }),
    });
    const pie = await screen.findByText(/^No localizado con certeza en el pliego:/);
    await screen.findByText("Garantía definitiva del 5 %");
    expect(pie).toHaveTextContent(/Lotes · Criterios de adjudicación · Solvencia · Certificaciones/);
    expect(pie).not.toHaveTextContent(/Garantías/);
  });

  it("cada requisito lleva su veredicto o por qué no lo tiene", async () => {
    const item = (requisito: string, veredicto: string, motivo: string) => ({
      familia: "certifications",
      requisito,
      veredicto,
      motivo,
      evidencia: [{ documento_id: 7, page_number: 5, quote: requisito }],
      dato_organizacion: "ISO 9001",
      fuente: "pliego",
    });
    pintar(<FichaRequisitos licitacion={lic()} />, {
      oficiales: oficiales(),
      pliego: ficha("extracted", {
        certifications: ["ISO 9001", "ISO 27001", "ENS"].map((name) =>
          hecho({ name, description: name, scope: "company" }),
        ),
      }),
      checklist: {
        familias: [
          {
            familia: "certifications",
            etiqueta: "Certificaciones",
            veredicto: "no_cumple",
            items: [
              item("ISO 9001", "cumple", "La tienes."),
              item("ISO 27001", "no_cumple", "No la tienes."),
              { ...item("ENS", "desconocido", "Hay que contrastarlo a mano."), dato_organizacion: null },
            ],
          },
        ],
      },
    });
    const fila = async (nombre: string) => (await screen.findByText(nombre)).closest("li")!;
    await screen.findByText("Lo cumples");
    expect(await fila("ISO 9001")).toHaveTextContent("Lo cumples");
    expect(await fila("ISO 27001")).toHaveTextContent(/No lo cumples.*No la tienes\./);
    expect(await fila("ENS")).toHaveTextContent(/Sin contrastar.*Hay que contrastarlo a mano\./);
  });
});

describe("FichaRequisitos · lotes", () => {
  it("dice a cuántos lotes te puedes presentar, junto a ellos", async () => {
    pintarRequisitos(SIN_FICHA, {
      lotes: [{ numero: "1" }, { numero: "2" }, { numero: "3" }] as LicitacionDetail["lotes"],
      max_lotes_oferta: 2,
    });
    const lotes = await apartado("Lotes");
    expect(await within(lotes).findByText("Puedes presentarte a 2 de los 3 lotes.")).toBeInTheDocument();
  });

  it("si el pliego divide en lotes lo que el anuncio no, enseña los del pliego, también sin número", async () => {
    pintarRequisitos(
      ficha("extracted", {
        lots: [
          hecho({ lot_number: "1", name: "Soporte", description: "x" }),
          hecho({ lot_number: null, name: "Licencias", description: "x" }),
        ],
      }),
      { fuente: "bulk_202612" },
    );
    const lotes = await apartado("Lotes");
    expect(await within(lotes).findByText("Lote 1 · Soporte")).toBeInTheDocument();
    expect(within(lotes).getByText("Licencias")).toBeInTheDocument();
    expect(within(lotes).getByText("Extraído del pliego")).toBeInTheDocument();
    expect(screen.queryByText(UN_CONTRATO)).not.toBeInTheDocument();
  });

  it("si el anuncio ya trae los lotes, los del pliego no se pierden: van plegados, con lo que añaden", async () => {
    pintarRequisitos(
      ficha("extracted", {
        lots: [hecho({ lot_number: "1", name: "Soporte", description: "Soporte SAP en remoto", confidence: 0.6 })],
      }),
      { lotes: [{ numero: "1", titulo: "Lote de soporte" }] as LicitacionDetail["lotes"] },
    );
    const lotes = await apartado("Lotes");
    expect(await within(lotes).findByText("Lote 1 · Lote de soporte")).toBeVisible();
    const plegado = (await within(lotes).findByText("Lote 1 · Soporte")).closest("details");
    expect(plegado).not.toHaveAttribute("open");
    expect(plegado).toHaveTextContent(/Soporte SAP en remoto.*Confianza media/);
  });

  it.each(["pscp", "ted", "placsp_watched_company_awards", "placsp_watched_company_awards_bulk_202612", null])(
    "no dice que sea un solo contrato si los lotes de %s no se han leído",
    async (fuente) => {
      pintarRequisitos(
        ficha("extracted", { lots: [hecho({ lot_number: "1", name: "Soporte", description: "Soporte" })] }),
        { fuente, procedimiento: null },
      );
      const lotes = await apartado("Lotes");
      expect(await within(lotes).findByText("Lote 1 · Soporte")).toBeInTheDocument();
      expect(within(lotes).getByText("Extraído del pliego")).toBeInTheDocument();
      expect(screen.queryByText(UN_CONTRATO)).not.toBeInTheDocument();
    },
  );

  it.each([
    [
      "un único lote en el pliego no contradice al anuncio",
      ficha("extracted", { lots: [hecho({ lot_number: null, name: "Objeto", description: "x" })] }),
      {},
      oficiales(),
    ],
    [
      "un anuncio de la PSCP con condiciones y sin lotes sí es un solo contrato",
      SIN_FICHA,
      { fuente: "pscp" },
      { ...oficiales(ambito({ criterios: [criterio] })), fuente: "pscp" },
    ],
    [
      "un aviso TED ya leído sin lotes sí es un solo contrato",
      SIN_FICHA,
      { fuente: "ted", procedimiento: "1" },
      oficiales(),
    ],
  ])("%s", async (_caso, pliego, extra, oficial) => {
    pintarRequisitos(pliego, extra, oficial);
    expect(await screen.findByText(UN_CONTRATO)).toBeInTheDocument();
  });

  it("separa lo del expediente de lo de cada lote, y sin escala publicada no pinta un porcentaje", async () => {
    pintarRequisitos(
      SIN_FICHA,
      {},
      oficiales(
        ambito({ garantias: [{ orden: 1, porcentaje: 5 }] }),
        ambito({
          lote_numero: "2",
          lote_titulo: "Soporte Oracle",
          criterios: [{ ...criterio, peso: 70, peso_pct: null }],
          garantias: [{ orden: 1, importe: 4800, moneda: "EUR" }],
        }),
      ),
    );
    const garantias = await apartado("Garantías");
    expect(within(garantias).getByText("5%")).toBeInTheDocument();
    const rotulo = within(garantias).getByText("Lote 2 · Soporte Oracle");
    expect(rotulo.nextElementSibling).toHaveTextContent(/4\.?800\s€/);
    const criterios = within(await apartado("Criterios de adjudicación"));
    expect(criterios.getByText("Peso publicado: 70")).toBeInTheDocument();
    expect(criterios.queryByText("70%")).not.toBeInTheDocument();
  });
});

describe("FichaRequisitos · de dónde sale", () => {
  const conCriterio = (extra: object) => ({ ...oficiales(ambito({ criterios: [criterio] })), ...extra });
  const fuentes = async () => screen.findByText("Anuncio").then((dt) => dt.closest("dl")!);

  it("dice de qué publicación es el anuncio, cuándo se leyó y la enlaza", async () => {
    const url = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl=16";
    pintarRequisitos(SIN_FICHA, {}, conCriterio({ url_publicacion: url, actualizado: "2026-10-12T10:00:00Z" }));
    expect(await fuentes()).toHaveTextContent("PLACSP, leído el 12 oct 2026.");
    expect(screen.getByRole("link", { name: /Ver la publicación en PLACSP/ })).toHaveAttribute("href", url);
  });

  it.each([
    ["una republicación nombra el expediente original", {}, /Es el del expediente original PLACSP-1/],
    ["lo de TED se rotula como TED, no como republicación", { fuente: "ted" }, /Diario Oficial de la UE/],
    ["lo de la PSCP se rotula como PSCP", { fuente: "pscp", licitacion_id: "L" }, /PSCP\./],
  ])("%s", async (_caso, extra, texto) => {
    pintarRequisitos(SIN_FICHA, {}, conCriterio({ licitacion_id: "PLACSP-1", ...extra }));
    expect(await fuentes()).toHaveTextContent(texto);
    // Es información, no un aviso: `note` se guarda para lo que conviene revisar.
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });

  it("si los pliegos son del expediente original lo dice, y el voto lleva ese", async () => {
    pintarRequisitos(ficha("extracted", {}, { licitacion_id: "PLACSP-1" }));
    expect(await screen.findByText(/pliegos del expediente original PLACSP-1/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Respuesta no útil" }));
    expect(votar).toHaveBeenCalledWith(expect.objectContaining({ modo: "ficha", licitacion_id: "PLACSP-1" }));
  });

  it("sin ficha del pliego, el anuncio se ve igual y la extracción se ofrece aparte", async () => {
    pintarRequisitos(SIN_FICHA, {}, conCriterio({}));
    expect(await screen.findByText("Oferta económica")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Extraer pliego" })).toBeInTheDocument();
    // El botón monta otro observador de la ficha: si repitiera el 404, no pararía nunca.
    const peticiones = fetchWithAuth.mock.calls.filter(([url]) => String(url).endsWith("/ficha-pliego"));
    expect(peticiones).toHaveLength(1);
  });

  it("si no se pudo consultar la ficha del pliego, se puede reintentar", async () => {
    pintarRequisitos(new ApiError(503, "caída"));
    fetchWithAuth.mockClear();
    fireEvent.click(await screen.findByRole("button", { name: "Reintentar" }));
    expect(fetchWithAuth).toHaveBeenCalledWith("/api/v1/licitaciones/L/ficha-pliego");
    expect(screen.queryByRole("button", { name: "Extraer pliego" })).not.toBeInTheDocument();
  });

  it("una cita nombra documento y página, y abre la página con el fragmento resaltado", async () => {
    const quote = "El precio tiene un peso del 55%.";
    pintar(<FichaRequisitos licitacion={lic()} />, {
      oficiales: oficiales(),
      pliego: ficha("extracted", {
        award_criteria: [
          hecho({
            name: "Precio",
            description: "x",
            weight_pct: 55,
            evidence: [{ documento_id: 7, page_number: 3, quote, start_offset: 12, end_offset: 44 }],
          }),
        ],
      }),
      documentos: { items: [{ id: 7, tipo: "legal", uri: "https://placsp.example/7.pdf", filename: "PCAP.pdf" }] },
      pagina: {
        documento_id: 7,
        page_number: 3,
        texto: `Cláusula 9. ${quote} Resto.`,
        total_paginas: 20,
        resaltado_inicio: 12,
        resaltado_fin: 44,
        filename: "PCAP.pdf",
      },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Ver la cita en PCAP.pdf, página 3" }));
    const visor = await screen.findByRole("dialog");
    await waitFor(() => expect(visor.querySelector("mark")).toHaveTextContent(quote));
    expect(visor).toHaveTextContent("PCAP.pdf · página 3 de 20");
  });
});

describe("FichaDescripcion", () => {
  it.each([
    ["cuando la fuente solo da el título", null],
    ["cuando repite los metadatos de la fuente", "Id licitación: 200/2026; Órgano de Contratación: X; Estado: PUB"],
  ])("no desaparece %s", (_caso, descripcion) => {
    render(<FichaDescripcion licitacion={lic({ descripcion })} />);
    expect(screen.getByRole("heading", { name: "Descripción" })).toBeInTheDocument();
    expect(screen.getByText("Sin descripción aparte del título.")).toBeInTheDocument();
  });
});
