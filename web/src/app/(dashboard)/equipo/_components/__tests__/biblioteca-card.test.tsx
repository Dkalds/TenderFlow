/** CU-45 — la biblioteca de documentos en Equipo, con la API doblada en `fetch` y los hooks de verdad. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import documentosApi from "@/test/fixtures/organization-documentos.json";
import politicaApi from "@/test/fixtures/pursuit-adjuntos-politica.json";
import { conProveedores } from "@/test/proveedores";
import { BibliotecaCard } from "../biblioteca-card";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const { guardarFichero, rol } = vi.hoisted(() => ({ guardarFichero: vi.fn(), rol: { puedeEscribir: true } }));
vi.mock("@/lib/export", () => ({ guardarFichero }));
vi.mock("@/hooks/use-organization", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organization")>()),
  useActiveOrganizationId: () => 7,
  usePuedeEscribir: () => rol.puedeEscribir,
}));

const BASE = "/api/v1/organizations/7/documentos";

/** Monta la tarjeta con la API doblada y devuelve las llamadas hechas con cada método. */
function montar({
  almacen = true,
  documentos = documentosApi,
  estado = 200,
}: { almacen?: boolean; documentos?: unknown[]; estado?: number } = {}) {
  const fetchMock = vi.fn(async (...call: unknown[]) => {
    const peticion = `${callMethod(call)} ${callUrl(call)}`;
    if (peticion === "GET /api/v1/pursuits/adjuntos/politica")
      return jsonResponse({ ...politicaApi, almacen_disponible: almacen });
    if (peticion === "GET /api/v1/organizations/7/capabilities")
      return jsonResponse({ organization_id: 7, certificaciones: [] });
    if (peticion === `GET ${BASE}/4/enlace`) return jsonResponse({ path: `${BASE}/4/descargar?t=x`, expira_en: 9 });
    if (peticion.startsWith(`GET ${BASE}/4/descargar`)) return new Response("%PDF");
    if (peticion === `GET ${BASE}`) return jsonResponse(estado === 200 ? documentos : { detail: "fallo" }, estado);
    if (callMethod(call) === "DELETE") return new Response(null, { status: 204 });
    if (callMethod(call) === "PATCH") return jsonResponse(documentosApi[0]);
    if (callMethod(call) === "POST") return jsonResponse(documentosApi[0], 201);
    throw new Error(`petición inesperada: ${peticion}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<BibliotecaCard organizationId={7} />, { wrapper: conProveedores() });
  return (metodo: string) =>
    fetchMock.mock.calls.filter((call) => callMethod(call) === metodo) as unknown as [string, RequestInit][];
}

afterEach(() => {
  vi.unstubAllGlobals();
  rol.puedeEscribir = true;
  vi.clearAllMocks();
});

describe("BibliotecaCard", () => {
  it("lista con su vigencia, avisa de lo caducado y de la fecha que no cuadra, y filtra por tipo", async () => {
    montar();

    expect(await screen.findByText("ISO 27001")).toBeInTheDocument();
    expect(screen.getByText(/Hay 1 documento caducado\./)).toBeInTheDocument();
    expect(screen.getByText(/revisa cuál es la fecha buena/)).toBeInTheDocument();
    expect(screen.getByText(/Certificado · iso\.pdf · 2(,0)? KB · subido por Marta Díaz/)).toBeInTheDocument();
    expect(screen.getByText("Sin caducidad declarada")).toBeInTheDocument();

    fireEvent.keyDown(screen.getByRole("combobox", { name: "Filtrar por tipo" }), { key: "Enter" });
    fireEvent.click(await screen.findByRole("option", { name: "Currículum" }));
    expect(screen.queryByText("ISO 27001")).not.toBeInTheDocument();
    expect(screen.getByText("CV jefa de proyecto")).toBeInTheDocument();
  });

  it("sube con el título en cabecera, no en la URL", async () => {
    const llamadas = montar({ documentos: [] });
    expect(await screen.findByText("La biblioteca está vacía")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Subir documento" }));

    const enviar = screen.getByRole("button", { name: "Guardar en la biblioteca" });
    fireEvent.click(enviar);
    expect(screen.getByText("Elige el fichero que quieres guardar.")).toBeInTheDocument();
    expect(llamadas("POST")).toHaveLength(0);

    const fichero = new File(["%PDF-1.4"], "Póliza RC.pdf", { type: "" });
    fireEvent.change(screen.getByLabelText("Elegir el fichero que se guarda"), { target: { files: [fichero] } });
    // Prellenado con el nombre del fichero, sin la extensión.
    expect(screen.getByLabelText("Título")).toHaveValue("Póliza RC");
    fireEvent.change(screen.getByLabelText(/^Vigente hasta/), { target: { value: "2027-03-01" } });
    fireEvent.click(enviar);

    await waitFor(() => expect(llamadas("POST")).toHaveLength(1));
    const [url, init] = llamadas("POST")[0]!;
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
    const llamadas = montar();
    fireEvent.click(await screen.findByRole("button", { name: "Corregir ISO 27001" }));
    const formulario = within(screen.getByRole("form", { name: "Corregir ISO 27001" }));
    expect(formulario.queryByLabelText("Fichero")).not.toBeInTheDocument();
    fireEvent.change(formulario.getByLabelText(/^Vigente hasta/), { target: { value: "" } });
    fireEvent.click(formulario.getByRole("button", { name: "Guardar cambios" }));

    await waitFor(() => expect(llamadas("PATCH")).toHaveLength(1));
    const [url, init] = llamadas("PATCH")[0]!;
    expect(url).toBe(`${BASE}/4`);
    expect(JSON.parse(String(init.body))).toEqual({ titulo: "ISO 27001", tipo: "certificado", vigente_hasta: null });
  });

  it("borra en dos pasos y dice que las copias se quedan", async () => {
    const llamadas = montar();
    fireEvent.click(await screen.findByRole("button", { name: "Borrar ISO 27001" }));
    expect(screen.getByText(/Las copias que ya estén en una oportunidad se quedan/)).toBeInTheDocument();
    expect(llamadas("DELETE")).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: "Borrar" }));
    await waitFor(() => expect(llamadas("DELETE")).toHaveLength(1));
    expect(llamadas("DELETE")[0]![0]).toBe(`${BASE}/4`);
  });

  it("con acceso de lectura se descarga, por el enlace firmado, y nada más", async () => {
    rol.puedeEscribir = false;
    montar();

    fireEvent.click(await screen.findByRole("button", { name: "Descargar ISO 27001" }));
    await waitFor(() => expect(guardarFichero).toHaveBeenCalledWith("iso.pdf", expect.anything()));
    expect(screen.queryByRole("button", { name: /Subir|Borrar|Corregir/ })).not.toBeInTheDocument();
    expect(screen.getByText(/Tienes acceso de lectura/)).toBeInTheDocument();
  });

  it("sin almacén lo dice y no ofrece subir ni descargar", async () => {
    montar({ almacen: false });

    expect(await screen.findByText("Este entorno no guarda documentos")).toBeInTheDocument();
    await screen.findByText("ISO 27001");
    expect(screen.queryByRole("button", { name: /Subir|Descargar/ })).not.toBeInTheDocument();
  });

  it("si la lista falla, no dice que esté vacía", async () => {
    montar({ estado: 500 });

    expect(await screen.findByText("No se pudo cargar la biblioteca")).toBeInTheDocument();
    expect(screen.queryByText("La biblioteca está vacía")).not.toBeInTheDocument();
  });
});
