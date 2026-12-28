/**
 * CU-45 — la biblioteca de documentos en Equipo, con la API doblada en `fetch` y
 * los hooks de verdad.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import documentosApi from "@/test/fixtures/organization-documentos.json";
import { BibliotecaCard } from "../biblioteca-card";

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("@/lib/toast", () => ({ toast }));
const guardarFichero = vi.hoisted(() => vi.fn());
vi.mock("@/lib/export", () => ({ guardarFichero }));
const rol = vi.hoisted(() => ({ puedeEscribir: true }));
vi.mock("@/hooks/use-organization", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/use-organization")>();
  return { ...actual, useActiveOrganizationId: () => 7, usePuedeEscribir: () => rol.puedeEscribir };
});

const BASE = "/api/v1/organizations/7/documentos";
const POLITICA = {
  almacen_disponible: true,
  max_bytes: 25 * 1024 * 1024,
  tipos: [{ content_type: "application/pdf", extensiones: [".pdf"] }],
  indexado_max_documentos: 5,
  indexado_max_bytes: 1,
  indexado_tipos: [],
};
const [ISO, CV] = documentosApi;

function servir({
  politica = POLITICA,
  documentos = [ISO, CV],
  estado = 200,
}: { politica?: unknown; documentos?: unknown[]; estado?: number } = {}) {
  const fetchMock = vi.fn((...call: unknown[]) => {
    const url = callUrl(call);
    const metodo = callMethod(call);
    if (url.startsWith("/api/v1/pursuits/adjuntos/politica")) return Promise.resolve(jsonResponse(politica));
    if (url.startsWith("/api/v1/organizations/7/capabilities")) {
      return Promise.resolve(jsonResponse({ organization_id: 7, certificaciones: [] }));
    }
    if (url === `${BASE}/4/enlace`)
      return Promise.resolve(jsonResponse({ path: `${BASE}/4/descargar?t=x`, expira_en: 9 }));
    if (url.startsWith(`${BASE}/4/descargar`)) return Promise.resolve(new Response("%PDF", { status: 200 }));
    if (metodo === "DELETE") return Promise.resolve(new Response(null, { status: 204 }));
    if (metodo === "PATCH") return Promise.resolve(jsonResponse(ISO));
    if (metodo === "POST") return Promise.resolve(jsonResponse(ISO, 201));
    if (url === BASE) return Promise.resolve(jsonResponse(estado === 200 ? documentos : { detail: "fallo" }, estado));
    return Promise.reject(new Error(`petición inesperada: ${metodo} ${url}`));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function montar() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <BibliotecaCard organizationId={7} />
    </QueryClientProvider>,
  );
}

function llamadas(fetchMock: ReturnType<typeof servir>, metodo: string) {
  return fetchMock.mock.calls.filter((call) => callMethod(call) === metodo) as unknown as [string, RequestInit][];
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  rol.puedeEscribir = true;
  vi.clearAllMocks();
});

describe("BibliotecaCard", () => {
  it("lista con su vigencia, avisa de lo caducado y señala la fecha que no cuadra con el perfil", async () => {
    servir();
    montar();

    expect(await screen.findByText("ISO 27001")).toBeInTheDocument();
    expect(screen.getByText(/Hay 1 documento caducado\./)).toBeInTheDocument();
    expect(screen.getByText(/revisa cuál es la fecha buena/)).toBeInTheDocument();
    expect(screen.getByText(/Certificado · iso\.pdf · 2(,0)? KB · subido por Marta Díaz/)).toBeInTheDocument();
    expect(screen.getByText("Sin caducidad declarada")).toBeInTheDocument();
  });

  it("filtra por tipo", async () => {
    servir();
    montar();
    await screen.findByText("ISO 27001");

    fireEvent.keyDown(screen.getByRole("combobox", { name: "Filtrar por tipo" }), { key: "Enter" });
    fireEvent.click(await screen.findByRole("option", { name: "Currículum" }));

    expect(screen.queryByText("ISO 27001")).not.toBeInTheDocument();
    expect(screen.getByText("CV jefa de proyecto")).toBeInTheDocument();
  });

  it("sube con el título en cabecera, no en la URL", async () => {
    const fetchMock = servir({ documentos: [] });
    montar();
    expect(await screen.findByText("La biblioteca está vacía")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Subir documento" }));

    const enviar = screen.getByRole("button", { name: "Guardar en la biblioteca" });
    fireEvent.click(enviar);
    expect(screen.getByText("Elige el fichero que quieres guardar.")).toBeInTheDocument();
    expect(llamadas(fetchMock, "POST")).toHaveLength(0);

    const fichero = new File(["%PDF-1.4"], "Póliza RC.pdf", { type: "" });
    fireEvent.change(screen.getByLabelText("Elegir el fichero que se guarda"), { target: { files: [fichero] } });
    // Prellenado con el nombre del fichero, sin la extensión.
    expect(screen.getByLabelText("Título")).toHaveValue("Póliza RC");
    fireEvent.change(screen.getByLabelText(/^Vigente hasta/), { target: { value: "2027-03-01" } });
    fireEvent.click(enviar);

    await waitFor(() => expect(llamadas(fetchMock, "POST")).toHaveLength(1));
    const [url, init] = llamadas(fetchMock, "POST")[0]!;
    expect(url).toBe(`${BASE}?tipo=certificado&vigente_hasta=2027-03-01`);
    expect(init.body).toBe(fichero);
    expect(init.headers).toMatchObject({
      "Content-Type": "application/pdf",
      "X-Filename": "P%C3%B3liza%20RC.pdf",
      "X-Titulo": "P%C3%B3liza%20RC",
    });
    await waitFor(() => expect(screen.queryByLabelText("Título")).not.toBeInTheDocument());
  });

  it("corrige la ficha sin pedir otra vez el fichero", async () => {
    const fetchMock = servir();
    montar();
    fireEvent.click(await screen.findByRole("button", { name: "Corregir ISO 27001" }));
    const formulario = screen.getByRole("form", { name: "Corregir ISO 27001" });
    expect(within(formulario).queryByLabelText("Fichero")).not.toBeInTheDocument();
    fireEvent.change(within(formulario).getByLabelText(/^Vigente hasta/), { target: { value: "" } });
    fireEvent.click(within(formulario).getByRole("button", { name: "Guardar cambios" }));

    await waitFor(() => expect(llamadas(fetchMock, "PATCH")).toHaveLength(1));
    const [url, init] = llamadas(fetchMock, "PATCH")[0]!;
    expect(url).toBe(`${BASE}/4`);
    expect(JSON.parse(String(init.body))).toEqual({ titulo: "ISO 27001", tipo: "certificado", vigente_hasta: null });
  });

  it("descarga por el enlace firmado", async () => {
    servir();
    montar();
    fireEvent.click(await screen.findByRole("button", { name: "Descargar ISO 27001" }));

    await waitFor(() => expect(guardarFichero).toHaveBeenCalledWith("iso.pdf", expect.anything()));
  });

  it("borra en dos pasos y dice que las copias se quedan", async () => {
    const fetchMock = servir();
    montar();
    fireEvent.click(await screen.findByRole("button", { name: "Borrar ISO 27001" }));
    expect(screen.getByText(/Las copias que ya estén en una oportunidad se quedan/)).toBeInTheDocument();
    expect(llamadas(fetchMock, "DELETE")).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: "Borrar" }));
    await waitFor(() => expect(llamadas(fetchMock, "DELETE")).toHaveLength(1));
    expect(llamadas(fetchMock, "DELETE")[0]![0]).toBe(`${BASE}/4`);
  });

  it("con acceso de lectura se descarga y nada más", async () => {
    rol.puedeEscribir = false;
    servir();
    montar();

    expect(await screen.findByRole("button", { name: "Descargar ISO 27001" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Subir|Borrar|Corregir/ })).not.toBeInTheDocument();
    expect(screen.getByText(/Tienes acceso de lectura/)).toBeInTheDocument();
  });

  it("sin almacén lo dice y no ofrece subir ni descargar", async () => {
    servir({ politica: { ...POLITICA, almacen_disponible: false } });
    montar();

    expect(await screen.findByText("Este entorno no guarda documentos")).toBeInTheDocument();
    await screen.findByText("ISO 27001");
    expect(screen.queryByRole("button", { name: /Subir|Descargar/ })).not.toBeInTheDocument();
  });

  it("si la lista falla, no dice que esté vacía", async () => {
    servir({ estado: 500 });
    montar();

    expect(await screen.findByText("No se pudo cargar la biblioteca")).toBeInTheDocument();
    expect(screen.queryByText("La biblioteca está vacía")).not.toBeInTheDocument();
  });
});
