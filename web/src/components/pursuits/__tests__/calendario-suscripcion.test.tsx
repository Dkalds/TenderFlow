/** El enlace de suscripción: la URL absoluta que se pega en Google, Apple u Outlook. */
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CalendarioSuscripcion } from "@/components/pursuits/calendario-suscripcion";
import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
import { apiResponde, pedidas, servir } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const PATH = "/api/v1/exports/calendario.ics?token=firma";
const URL_ABSOLUTA = `${window.location.origin}${PATH}`;
const writeText = vi.fn<(texto: string) => Promise<void>>();

beforeEach(() => {
  vi.clearAllMocks();
  writeText.mockResolvedValue(undefined);
  Object.assign(navigator, { clipboard: { writeText } });
});

const abrir = () => {
  render(<CalendarioSuscripcion />, { wrapper: conProveedores() });
  fireEvent.click(screen.getByRole("button", { name: "Calendario" }));
};
const campo = () => screen.getByRole("textbox", { name: "URL de suscripción al calendario" });
const copiar = () => screen.getByRole("button", { name: "Copiar" });

describe("CalendarioSuscripcion", () => {
  it("copia la URL entera, con su origen: con la ruta sola ningún calendario se suscribe", async () => {
    const fetchMock = apiResponde(200, { path: PATH, eventos: 3 });
    abrir();

    await screen.findByDisplayValue(URL_ABSOLUTA);
    fireEvent.click(copiar());

    expect(await screen.findByRole("button", { name: "Copiado" })).toBeInTheDocument();
    expect(writeText).toHaveBeenCalledWith(URL_ABSOLUTA);
    expect(toast.success).toHaveBeenCalledWith("Enlace copiado");
    expect(pedidas(fetchMock)).toEqual(["GET /api/v1/exports/calendario/enlace"]);
    expect(screen.getByRole("link", { name: /Descargar \.ics/ })).toHaveAttribute("href", PATH);
  });

  it.each([
    [1, /Hoy contiene 1 evento\./],
    [3, /Hoy contiene 3 eventos\./],
  ])("con %i dice «%s»", async (eventos, frase) => {
    apiResponde(200, { path: PATH, eventos });
    abrir();

    expect(await screen.findByText(frase)).toBeInTheDocument();
  });

  it("si el navegador no deja copiar, lo dice y la URL sigue a la vista", async () => {
    writeText.mockRejectedValue(new Error("sin permiso"));
    apiResponde(200, { path: PATH, eventos: 3 });
    abrir();

    await screen.findByDisplayValue(URL_ABSOLUTA);
    fireEvent.click(copiar());

    await vi.waitFor(() => expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/No se pudo copiar/)));
    expect(campo()).toHaveValue(URL_ABSOLUTA);
    expect(copiar()).toBeInTheDocument();
  });

  it("mientras llega el enlace no hay nada que copiar ni que descargar", async () => {
    servir(() => new Promise(() => undefined));
    abrir();

    expect(campo()).toHaveValue("Generando enlace…");
    expect(copiar()).toBeDisabled();
    expect(screen.queryByRole("link", { name: /Descargar/ })).not.toBeInTheDocument();
  });

  it("si la API falla, el error sale en el sitio del enlace", async () => {
    apiResponde(500, { detail: "sin firma" });
    abrir();

    expect(await screen.findByText("No se pudo generar el enlace del calendario")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });
});
