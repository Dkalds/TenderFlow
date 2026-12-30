/** CU-37 — citas de documentos propios en el Investigador y en el guion, y el evento del stream que las trae. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { CitasOrganizacion } from "@/components/pursuits/citas-organizacion";
import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { streamAsk } from "@/lib/ask-stream";
import type { CitaOrganizacion } from "@/lib/api-types";
import { conProveedores } from "@/test/proveedores";

const guardarFichero = vi.hoisted(() => vi.fn());
vi.mock("@/lib/export", () => ({ guardarFichero }));
vi.mock("@/hooks/use-organization", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organization")>()),
  useActiveOrganizationId: () => 7,
}));

const CITA: CitaOrganizacion = {
  attachment_id: 11,
  filename: "Propuesta técnica.pdf",
  page_number: 3,
  cita: "Migramos el ERP de la Diputación en nueve meses.",
  pursuit_id: 42,
  licitacion_id: "EXP-1",
  licitacion_titulo: "Migración del ERP provincial",
};

const montar = (citas: CitaOrganizacion[]) =>
  render(<CitasOrganizacion citas={citas} />, { wrapper: conProveedores() });

afterEach(() => vi.unstubAllGlobals());

describe("CitasOrganizacion", () => {
  it("rotula el extracto como documento de la organización, con fichero, página y oportunidad", () => {
    montar([CITA, { ...CITA, attachment_id: 12, filename: "Anexo.txt", page_number: null, licitacion_titulo: null }]);

    expect(screen.getByText("De documentos de tu organización (2)")).toBeInTheDocument();
    expect(screen.getByText("Propuesta técnica.pdf, p. 3")).toBeInTheDocument();
    expect(screen.getAllByText("Migramos el ERP de la Diputación en nueve meses.")).toHaveLength(2);
    expect(screen.getByRole("link", { name: "Oportunidad: Migración del ERP provincial" })).toHaveAttribute(
      "href",
      "/oportunidades/42",
    );
    // Sin página ni título, se dice lo que hay: el fichero y el expediente.
    expect(screen.getByText("Anexo.txt")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Oportunidad: EXP-1" })).toBeInTheDocument();
  });

  it("sin citas no ocupa sitio", () => {
    expect(montar([]).container).toBeEmptyDOMElement();
  });

  it("descarga el fichero por el enlace firmado, con la organización", async () => {
    const fetchMock = vi.fn((...call: unknown[]) =>
      Promise.resolve(
        callUrl(call).startsWith("/api/v1/pursuits/adjuntos/11/enlace")
          ? jsonResponse({ path: "/api/v1/pursuits/adjuntos/11/descargar?exp=9&t=abc", expira_en: 9 })
          : new Response("%PDF"),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    montar([CITA]);

    fireEvent.click(screen.getByRole("button", { name: "Descargar Propuesta técnica.pdf" }));

    await waitFor(() => expect(guardarFichero).toHaveBeenCalledWith("Propuesta técnica.pdf", expect.anything()));
    expect(fetchMock.mock.calls.map((call) => callUrl(call))).toEqual([
      "/api/v1/pursuits/adjuntos/11/enlace?organization_id=7",
      "/api/v1/pursuits/adjuntos/11/descargar?exp=9&t=abc&organization_id=7",
    ]);
  });
});

it("fuentes_organizacion llega al resultado y al callback sin mezclarse con las fuentes del pliego", async () => {
  const cuerpo = `data: ${JSON.stringify({ fuentes_organizacion: [CITA] })}\ndata: {"text": "respuesta"}\ndata: [DONE]\n`;
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response(cuerpo, { headers: { "content-type": "text/event-stream" } })),
  );
  const onFuentesOrganizacion = vi.fn();

  const resultado = await streamAsk({ question: "¿qué metodología?", onToken: () => {}, onFuentesOrganizacion });

  expect(onFuentesOrganizacion.mock.calls).toEqual([[[CITA]]]);
  expect(resultado).toMatchObject({ fuentesOrganizacion: [CITA], fuentes: [], answer: "respuesta" });
});
