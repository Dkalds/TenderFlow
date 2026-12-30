import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { useOrganizationStore } from "@/hooks/use-organization";
import type { DocumentoKit, TipoPlantilla } from "@/hooks/use-documento-kit";
import { respuestaDeContrato } from "@/test/contrato";

const h = vi.hoisted(() => ({ descargarBlob: vi.fn() }));
vi.mock("@/lib/export", () => ({ descargarBlob: h.descargarBlob }));
vi.mock("@/components/pliego/pagina-pliego-dialog", () => ({
  PaginaPliegoDialog: ({ cita }: { cita: { page_number: number } | null }) =>
    cita ? <p>página abierta {cita.page_number}</p> : null,
}));

import { KitDocumento } from "@/components/pursuits/kit-documento";

const DOCUMENTO = respuestaDeContrato("/api/v1/pursuits/{pursuit_id}/kit/documentos/{plantilla}");
const ORGANIZACION = { ...respuestaDeContrato("/api/v1/organizations")[0], id: 1 };

/** Monta el documento ya abierto y devuelve las URL pedidas de sus rutas. */
function abrir(documento: DocumentoKit | null, plantilla: TipoPlantilla = "declaracion_responsable") {
  const urls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((...call: unknown[]) => {
      const url = callUrl(call);
      if (url.includes("/organizations")) return Promise.resolve(jsonResponse([ORGANIZACION]));
      urls.push(url);
      if (documento == null) return Promise.resolve(jsonResponse({ detail: "no" }, 404));
      return Promise.resolve(url.includes(".docx") ? new Response("docx") : jsonResponse(documento));
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <KitDocumento pursuitId={4} licitacionId="LIC-1" plantilla={plantilla} nombre="Anexo II" />
    </QueryClientProvider>,
  );
  expect(urls).toEqual([]);
  const boton = screen.getByRole("button", { name: "Preparar Anexo II en Word" });
  expect(boton).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(boton);
  return urls;
}

beforeEach(() => {
  h.descargarBlob.mockReset();
  useOrganizationStore.setState({ activeOrganizationId: 1 });
});
afterEach(() => {
  useOrganizationStore.setState({ activeOrganizationId: null });
  vi.unstubAllGlobals();
});

describe("KitDocumento", () => {
  it("dice qué falta y dónde se arregla antes de descargar", async () => {
    const volumen = { campo: "volumen de negocios por ejercicio", donde: "capacidad" as const };
    abrir({ ...DOCUMENTO, faltan: [...(DOCUMENTO.faltan ?? []), volumen] });
    expect(await screen.findByText("Qué falta (4)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Datos de tu organización" })).toHaveAttribute(
      "href",
      "/equipo?tab=organizacion#datos-oferta",
    );
    expect(screen.getByRole("link", { name: "Capacidad de tu organización" })).toHaveAttribute(
      "href",
      "/equipo?tab=organizacion#capacidad",
    );
    expect(screen.getByText("domicilio")).toBeInTheDocument();
    expect(screen.getByText("DNI de quien firma")).toBeInTheDocument();
    expect(screen.queryByText("En esta oportunidad")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Tipo de IVA (%)")).not.toBeInTheDocument();
  });

  it("si el pliego trae su modelo lo dice y abre su página", async () => {
    abrir(DOCUMENTO);
    expect(await screen.findByText("El pliego trae su propio modelo: usa ese")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Ver la cita de ANEXO II.*página 31/ }));
    expect(screen.getByText("página abierta 31")).toBeInTheDocument();
  });

  it("distingue «no lo hemos encontrado» de «no hemos podido mirar»", async () => {
    abrir({ ...DOCUMENTO, modelos_pliego: [], modelos_sin_comprobar: true });
    expect(await screen.findByText(/No tenemos el texto del pliego/)).toBeInTheDocument();
    expect(screen.queryByText(/No hemos encontrado un modelo propio/)).not.toBeInTheDocument();
  });

  it("a quien no administra le dice por qué falta el NIF, sin mandarle a editarlo", async () => {
    abrir({ ...DOCUMENTO, identidad_restringida: true });
    expect(await screen.findByText(/Solo los ve quien administra/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Identidad fiscal/ })).not.toBeInTheDocument();
  });

  it("la oferta económica se descarga con el IVA escrito, y uno imposible no se manda", async () => {
    const urls = abrir({ ...DOCUMENTO, plantilla: "oferta_economica" }, "oferta_economica");
    const iva = await screen.findByLabelText("Tipo de IVA (%)");
    expect(screen.getByText(/El precio sale de tu oferta prevista, sin IVA/)).toBeInTheDocument();

    fireEvent.change(iva, { target: { value: "210" } });
    expect(screen.getByText(/Escribe un porcentaje entre 0 y 100/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Descargar Word" })).toBeDisabled();

    fireEvent.change(iva, { target: { value: "5,5" } });
    fireEvent.click(screen.getByRole("button", { name: "Descargar Word" }));
    await waitFor(() => expect(h.descargarBlob).toHaveBeenCalled());
    expect(h.descargarBlob.mock.calls[0][0]).toBe("oferta-economica-oportunidad-4.docx");
    const descarga = urls.find((url) => url.includes(".docx"))!;
    expect(descarga).toContain("/kit/documentos/oferta_economica.docx?");
    expect(descarga).toContain("iva_pct=5.5");
    expect(descarga).toContain("organization_id=1");
    expect(urls.some((url) => url.includes("iva_pct=210"))).toBe(false);
    // La lista se vuelve a pedir con el mismo tipo que el fichero.
    await waitFor(() => expect(urls.some((url) => !url.includes(".docx") && url.includes("iva_pct=5.5"))).toBe(true));
  });

  it("si falla lo dice y no ofrece descargar", async () => {
    abrir(null);
    expect(await screen.findByText("No se pudo preparar el documento")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Descargar Word" })).not.toBeInTheDocument();
  });
});
