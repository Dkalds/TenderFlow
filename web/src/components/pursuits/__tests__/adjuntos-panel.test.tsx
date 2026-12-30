/**
 * CU-27 — los adjuntos del equipo en la ficha de la oportunidad, con la API
 * doblada en `fetch` y los hooks de verdad: se fija qué se pide y con qué,
 * además de lo que se ve.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { renderConQuery } from "@/components/pliego/__tests__/pliego-render";
import { AdjuntosPanel } from "@/components/pursuits/adjuntos-panel";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("@/lib/toast", () => ({ toast }));

const guardarFichero = vi.hoisted(() => vi.fn());
vi.mock("@/lib/export", () => ({ guardarFichero }));

const rol = vi.hoisted(() => ({ puedeEscribir: true }));
vi.mock("@/hooks/use-organization", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organization")>()),
  useActiveOrganizationId: () => 7,
  usePuedeEscribir: () => rol.puedeEscribir,
}));

const POLITICA = {
  almacen_disponible: true,
  max_bytes: 25 * 1024 * 1024,
  tipos: [
    { content_type: "application/pdf", extensiones: [".pdf"] },
    { content_type: "text/csv", extensiones: [".csv"] },
  ],
  indexado_max_documentos: 5,
  indexado_max_bytes: 5 * 1024 * 1024,
  indexado_tipos: ["application/pdf"],
};

const ADJUNTO = {
  id: 11,
  pursuit_id: 3,
  organization_id: 7,
  filename: "Propuesta técnica.pdf",
  content_type: "application/pdf",
  size_bytes: 1536,
  sha256: "a".repeat(64),
  uploaded_by_user_id: 5,
  uploaded_by_name: "Marta Díaz",
  indexable: false,
  created_at: "2026-10-01T10:00:00Z",
};
const CITABLE = { ...ADJUNTO, indexable: true, index_status: "indexed" };

const DE_BIBLIOTECA = {
  id: 40,
  organization_id: 7,
  tipo: "certificado",
  titulo: "ISO 27001",
  vigente_hasta: "2026-01-31",
  estado: "caducado",
  filename: "iso.pdf",
  content_type: "application/pdf",
  size_bytes: 2048,
  sha256: "b".repeat(64),
  created_at: "2026-10-01T10:00:00Z",
};

const BIBLIOTECA = "/api/v1/organizations/7/documentos";
const ADJUNTOS = "/api/v1/pursuits/3/adjuntos";
const EL_ADJUNTO = "/api/v1/pursuits/adjuntos/11";

/** Monta el panel y devuelve cómo leer las peticiones de un método a una ruta. */
function montar({ politica = {}, adjuntos = [ADJUNTO], biblioteca = [DE_BIBLIOTECA] } = {}) {
  // Gana la primera que case: método y prefijo de la URL.
  const rutas: [string, string, () => Response][] = [
    ["GET", BIBLIOTECA, () => jsonResponse(biblioteca)],
    ["GET", "/api/v1/pursuits/adjuntos/politica", () => jsonResponse({ ...POLITICA, ...politica })],
    ["POST", ADJUNTOS, () => jsonResponse(ADJUNTO, 201)],
    ["GET", ADJUNTOS, () => jsonResponse(adjuntos)],
    ["GET", `${EL_ADJUNTO}/enlace`, () => jsonResponse({ path: `${EL_ADJUNTO}/descargar?exp=9&t=abc`, expira_en: 9 })],
    // Texto y no `Blob`: el de jsdom no es el que espera el `Response` de Node.
    ["GET", `${EL_ADJUNTO}/descargar`, () => new Response("%PDF")],
    ["PUT", `${EL_ADJUNTO}/indexable`, () => jsonResponse({ ...ADJUNTO, indexable: true, index_status: "pending" })],
    ["DELETE", EL_ADJUNTO, () => new Response(null, { status: 204 })],
  ];
  const fetchMock = vi.fn(async (...call: unknown[]) => {
    const [url, metodo] = [callUrl(call), callMethod(call)];
    const ruta = rutas.find(([m, prefijo]) => m === metodo && url.startsWith(prefijo));
    if (!ruta) throw new Error(`petición inesperada: ${metodo} ${url}`);
    return ruta[2]();
  });
  vi.stubGlobal("fetch", fetchMock);
  renderConQuery(<AdjuntosPanel pursuitId={3} />);
  return (metodo: string, prefijo: string) =>
    fetchMock.mock.calls.filter((call) => callMethod(call) === metodo && callUrl(call).startsWith(prefijo)) as [
      string,
      RequestInit,
    ][];
}

type Peticiones = ReturnType<typeof montar>;

/** Espera a que salga una sola petición así y la devuelve. */
async function peticion(peticiones: Peticiones, metodo: string, prefijo: string) {
  await waitFor(() => expect(peticiones(metodo, prefijo)).toHaveLength(1));
  return peticiones(metodo, prefijo)[0];
}

const cuerpo = (init: RequestInit) => JSON.parse(String(init.body));
const pulsar = async (name: string) => fireEvent.click(await screen.findByRole("button", { name }));
const interruptor = () => screen.findByRole("switch", { name: "Permitir que se cite Propuesta técnica.pdf" });

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
  rol.puedeEscribir = true;
});

describe("Añadir de la biblioteca (CU-45)", () => {
  it("no la pide hasta abrirla, avisa de lo caducado y manda copiar el documento", async () => {
    const peticiones = montar();
    const abrir = await screen.findByRole("button", { name: "Añadir de la biblioteca" });
    expect(abrir).toHaveAttribute("aria-expanded", "false");
    expect(peticiones("GET", BIBLIOTECA)).toHaveLength(0);

    fireEvent.click(abrir);
    const region = within(await screen.findByRole("region", { name: /Biblioteca de documentos/ }));
    expect(await region.findByText("ISO 27001")).toBeInTheDocument();
    expect(region.getByText(/^Caducad/)).toBeInTheDocument();
    fireEvent.click(region.getByRole("button", { name: "Añadir ISO 27001 a los adjuntos" }));

    const [url, init] = await peticion(peticiones, "POST", ADJUNTOS);
    expect(url).toBe(`${ADJUNTOS}/desde-biblioteca?organization_id=7`);
    expect(cuerpo(init)).toEqual({ documento_id: 40 });
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("«ISO 27001» añadido a los adjuntos"));
  });

  it("no ofrece añadir otra vez el mismo fichero", async () => {
    montar({ biblioteca: [{ ...DE_BIBLIOTECA, sha256: ADJUNTO.sha256 }] });
    await pulsar("Añadir de la biblioteca");
    expect(await screen.findByText("Ya está en los adjuntos")).toBeInTheDocument();
  });

  it("vacía, lleva a donde se llena", async () => {
    montar({ biblioteca: [] });
    await pulsar("Añadir de la biblioteca");
    expect(await screen.findByRole("link", { name: "Ir a la biblioteca" })).toHaveAttribute(
      "href",
      "/equipo?tab=organizacion",
    );
  });
});

describe("AdjuntosPanel", () => {
  it("lista los adjuntos con su tamaño, quién lo subió y cuándo", async () => {
    montar();
    expect(await screen.findByText("Propuesta técnica.pdf")).toBeInTheDocument();
    expect(screen.getByText(/1,5 KB · subido por Marta Díaz/)).toBeInTheDocument();
    // El tope y los tipos son los de la política, no una copia en la pantalla.
    expect(await screen.findByText("Hasta 25 MB por fichero. Se admiten .csv, .pdf.")).toBeInTheDocument();
  });

  const elegirFichero = async (fichero: File) => {
    await screen.findByText("Sin adjuntos todavía");
    fireEvent.change(screen.getByLabelText("Elegir el fichero que se adjunta"), { target: { files: [fichero] } });
  };

  it("sube con el tipo de la política y el nombre codificado como URI", async () => {
    const peticiones = montar({ adjuntos: [] });
    // El sistema operativo no dice el tipo (`type: ""`); la política sí.
    const fichero = new File(["%PDF-1.4"], "Oferta — v2.pdf", { type: "" });
    await elegirFichero(fichero);

    const [url, init] = await peticion(peticiones, "POST", ADJUNTOS);
    expect(url).toBe(`${ADJUNTOS}?organization_id=7`);
    expect(init.body).toBe(fichero);
    expect(init.headers).toMatchObject({
      "Content-Type": "application/pdf",
      "X-Filename": "Oferta%20%E2%80%94%20v2.pdf",
    });
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
  });

  it("no envía lo que el servidor va a rechazar y dice por qué", async () => {
    const peticiones = montar({ adjuntos: [] });
    await elegirFichero(new File(["MZ"], "instalador.exe", { type: "application/x-msdownload" }));

    expect(toast.error).toHaveBeenCalledWith("No se puede subir «instalador.exe»", {
      description: "Ese tipo de fichero no se admite. Se admiten: .csv, .pdf.",
    });
    expect(peticiones("POST", ADJUNTOS)).toHaveLength(0);
  });

  it("descarga por el enlace firmado, añadiendo la organización a su query", async () => {
    const peticiones = montar();
    await pulsar("Descargar Propuesta técnica.pdf");

    await waitFor(() => expect(guardarFichero).toHaveBeenCalledTimes(1));
    expect(toast.error).not.toHaveBeenCalled();
    expect(guardarFichero.mock.calls[0][0]).toBe("Propuesta técnica.pdf");
    expect(callUrl(peticiones("GET", `${EL_ADJUNTO}/descargar`)[0])).toBe(
      `${EL_ADJUNTO}/descargar?exp=9&t=abc&organization_id=7`,
    );
  });

  it("retira en dos pasos y solo al confirmar", async () => {
    const peticiones = montar();
    await pulsar("Retirar Propuesta técnica.pdf");
    expect(peticiones("DELETE", EL_ADJUNTO)).toHaveLength(0);

    const grupo = screen.getByRole("group", { name: "Confirmar retirada" });
    fireEvent.click(within(grupo).getByRole("button", { name: "Retirar" }));

    expect(callUrl(await peticion(peticiones, "DELETE", EL_ADJUNTO))).toBe(`${EL_ADJUNTO}?organization_id=7`);
  });

  it("quien solo lee ve, descarga y sabe qué se cita, pero no sube, retira ni cambia el permiso", async () => {
    rol.puedeEscribir = false;
    montar({ adjuntos: [CITABLE, { ...ADJUNTO, id: 12, filename: "Borrador.pdf" }] });

    expect(await screen.findByRole("button", { name: "Descargar Propuesta técnica.pdf" })).toBeInTheDocument();
    // Solo el que tiene el permiso: del borrador no se dice nada.
    expect(await screen.findByText("Se puede citar")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Subir adjunto/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Retirar/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.getByText(/Tienes acceso de lectura/)).toBeInTheDocument();
  });

  it("sin almacén lo dice y no ofrece subir ni descargar", async () => {
    montar({ politica: { almacen_disponible: false } });

    expect(await screen.findByText("Este entorno no guarda documentos")).toBeInTheDocument();
    await screen.findByText("Propuesta técnica.pdf");
    expect(screen.queryByRole("button", { name: /Subir adjunto/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Descargar/ })).not.toBeInTheDocument();
  });
});

describe("El permiso de cita por fichero (CU-37)", () => {
  const PERMISO = `${EL_ADJUNTO}/indexable`;
  const confirmacion = () => screen.queryByRole("group", { name: "Confirmar el permiso de cita" });

  it("dice los topes de las citas y permite citar en dos pasos, explicando antes lo que implica", async () => {
    const peticiones = montar();
    expect(
      await screen.findByText(/hasta 5 a la vez en tu organización, de 5 MB como mucho cada uno \(\.pdf\)/),
    ).toBeInTheDocument();
    expect(await interruptor()).not.toBeChecked();

    fireEvent.click(await interruptor());
    // Activar no pide nada todavía: primero se dice quién lo verá y qué se guarda.
    expect(peticiones("PUT", PERMISO)).toHaveLength(0);
    const grupo = within(confirmacion()!);
    expect(grupo.getByText(/a cualquier\s+persona de tu organización, y a nadie de fuera/)).toBeInTheDocument();
    expect(grupo.getByText(/se borra si quitas\s+el permiso o retiras el fichero/)).toBeInTheDocument();

    fireEvent.click(grupo.getByRole("button", { name: "Permitir" }));
    const [url, init] = await peticion(peticiones, "PUT", PERMISO);
    expect(url).toBe(`${PERMISO}?organization_id=7`);
    expect(cuerpo(init)).toEqual({ indexable: true });
  });

  it("cancelar el permiso de cita no pide nada", async () => {
    const peticiones = montar();
    fireEvent.click(await interruptor());
    fireEvent.click(within(confirmacion()!).getByRole("button", { name: "Cancelar" }));

    expect(confirmacion()).not.toBeInTheDocument();
    expect(peticiones("PUT", PERMISO)).toHaveLength(0);
  });

  it("quitar el permiso es inmediato y enseña el estado del fichero", async () => {
    const peticiones = montar({ adjuntos: [CITABLE] });
    expect(await screen.findByText("Se puede citar")).toBeInTheDocument();
    fireEvent.click(await interruptor());

    const [, init] = await peticion(peticiones, "PUT", PERMISO);
    expect(cuerpo(init)).toEqual({ indexable: false });
  });

  it("un fichero que no se pudo leer lo dice con su motivo", async () => {
    const ilegible = { ...CITABLE, index_status: "sin_texto", index_error: "El PDF no tiene texto." };
    montar({ adjuntos: [ilegible] });
    expect(await screen.findByText("Sin texto que citar")).toBeInTheDocument();
    expect(screen.getByText("El PDF no tiene texto.")).toBeInTheDocument();
  });

  it("un tipo del que no se lee texto no ofrece el interruptor y dice por qué", async () => {
    montar({ adjuntos: [{ ...ADJUNTO, filename: "precios.csv", content_type: "text/csv" }] });
    expect(await screen.findByText(/No se puede citar: de este tipo de fichero/)).toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  });

  it("con las citas apagadas en el entorno no se ofrece el permiso", async () => {
    montar({ politica: { indexado_max_documentos: 0 } });
    await screen.findByText("Propuesta técnica.pdf");
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByText(/Puedes permitir que el Investigador/)).not.toBeInTheDocument();
  });
});
