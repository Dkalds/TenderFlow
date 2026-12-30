/**
 * F6.2 — reportar un dato incorrecto: el acuse dice a qué revisión llegó y solo un 201 cuenta.
 * Que se abre desde «Más acciones» lo fija `detail-inspector.test.tsx`.
 */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, screen } from "@testing-library/react";

vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));

import { registrarEvento } from "@/lib/analytics";
import { ReportarDatoDialog } from "@/components/pliego/reportar-dato";
import { TIPOS_REPORTE } from "@/hooks/use-reportar-dato";
import { escrituras } from "@/test/respuesta-api";
import { fetchPorRuta, renderConQuery } from "./pliego-render";

function pintar(...rutas: Parameters<typeof fetchPorRuta>) {
  const fetch = fetchPorRuta(...rutas);
  const onClose = vi.fn();
  renderConQuery(<ReportarDatoDialog licitacionId="LIC-1" onClose={onClose} />);
  return { fetch, onClose };
}
const elegir = (tipo: string) => fireEvent.click(screen.getByRole("radio", { name: tipo }));
const enviar = () => screen.getByRole("button", { name: "Enviar reporte" });

describe("ReportarDatoDialog", () => {
  it("ofrece todos los tipos de la API y no envía sin elegir uno", () => {
    pintar();
    expect(screen.getByRole("dialog")).toHaveTextContent("Reportar un dato incorrecto");
    expect(screen.getAllByRole("radio")).toHaveLength(Object.keys(TIPOS_REPORTE).length);
    expect(enviar()).toBeDisabled();
  });

  it("se cierra con «Cancelar»", () => {
    const { onClose } = pintar();
    fireEvent.click(screen.getByRole("button", { name: "Cancelar" }));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("envía tipo y comentario, dice a qué revisión llega y cuenta el tipo", async () => {
    const { fetch } = pintar([
      /reportes$/,
      { id_externo: "LIC-1", tipo: "duplicado", cola: "dedupe", created_at: "2026-09-18T10:00:00Z" },
      201,
    ]);
    elegir("Expediente duplicado");
    fireEvent.change(screen.getByLabelText(/Comentario/), { target: { value: " Es el mismo que LIC-0 " } });
    fireEvent.click(enviar());

    expect(await screen.findByText(/la revisión de duplicados/)).toBeInTheDocument();
    const reporte = { tipo: "duplicado", comentario: "Es el mismo que LIC-0" };
    expect(escrituras(fetch)).toEqual([["POST", "/api/v1/licitaciones/LIC-1/reportes", reporte]]);
    expect(registrarEvento).toHaveBeenCalledWith("dato_reportado", { tipo: "duplicado" });
  });

  it("un fallo se dice y no cuenta como reporte", async () => {
    pintar([/reportes$/, { detail: "Servicio no disponible" }, 503]);
    elegir("Otro");
    fireEvent.click(enviar());

    expect(await screen.findByRole("alert")).toHaveTextContent("No se pudo enviar el reporte");
    expect(registrarEvento).not.toHaveBeenCalled();
  });
});
