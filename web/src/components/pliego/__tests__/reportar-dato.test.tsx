/** F6.2 — reportar un dato incorrecto: el acuse dice a qué revisión llegó y solo un 201 cuenta. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen } from "@testing-library/react";

vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));

import { registrarEvento } from "@/lib/analytics";
import { callMethod, callUrl } from "@/hooks/__tests__/fetch-call";
import { ReportarDatoBoton } from "@/components/pliego/reportar-dato";
import { TIPOS_REPORTE } from "@/hooks/use-reportar-dato";
import { fetchPorRuta, renderConQuery } from "./pliego-render";

function abrir(...rutas: Parameters<typeof fetchPorRuta>) {
  const fetch = fetchPorRuta(...rutas);
  renderConQuery(<ReportarDatoBoton licitacionId="LIC-1" />);
  fireEvent.click(screen.getByRole("button", { name: "Reportar dato" }));
  return fetch;
}
const elegir = (tipo: string) => fireEvent.click(screen.getByRole("radio", { name: tipo }));
const enviar = () => screen.getByRole("button", { name: "Enviar reporte" });

beforeEach(() => {
  vi.clearAllMocks();
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ReportarDatoBoton", () => {
  it("ofrece todos los tipos de la API y no envía sin elegir uno", () => {
    abrir();
    expect(screen.getByRole("dialog")).toHaveTextContent("Reportar un dato incorrecto");
    expect(screen.getAllByRole("radio")).toHaveLength(Object.keys(TIPOS_REPORTE).length);
    expect(enviar()).toBeDisabled();
  });

  it("envía tipo y comentario, dice a qué revisión llega y cuenta el tipo", async () => {
    const fetch = abrir([
      /reportes$/,
      { id_externo: "LIC-1", tipo: "duplicado", cola: "dedupe", created_at: "2026-09-18T10:00:00Z" },
      201,
    ]);
    elegir("Expediente duplicado");
    fireEvent.change(screen.getByLabelText(/Comentario/), { target: { value: " Es el mismo que LIC-0 " } });
    fireEvent.click(enviar());

    expect(await screen.findByText(/la revisión de duplicados/)).toBeInTheDocument();
    const llamada = fetch.mock.calls[0];
    expect(callUrl(llamada)).toBe("/api/v1/licitaciones/LIC-1/reportes");
    expect(callMethod(llamada)).toBe("POST");
    expect(JSON.parse(String((llamada[1] as RequestInit).body))).toEqual({
      tipo: "duplicado",
      comentario: "Es el mismo que LIC-0",
    });
    expect(registrarEvento).toHaveBeenCalledWith("dato_reportado", { tipo: "duplicado" });
  });

  it("un fallo se dice y no cuenta como reporte", async () => {
    abrir([/reportes$/, { detail: "Servicio no disponible" }, 503]);
    elegir("Otro");
    fireEvent.click(enviar());

    expect(await screen.findByRole("alert")).toHaveTextContent("No se pudo enviar el reporte");
    expect(registrarEvento).not.toHaveBeenCalled();
  });
});
