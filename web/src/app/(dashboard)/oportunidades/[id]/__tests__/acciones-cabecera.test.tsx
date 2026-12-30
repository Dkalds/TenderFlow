import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

const { triggerDownload } = vi.hoisted(() => ({ triggerDownload: vi.fn() }));
vi.mock("@/lib/export", () => ({ triggerDownload }));
vi.mock("@/lib/toast", () => ({ toast: { error: vi.fn() } }));

import { AccionesCabecera } from "../_components/acciones-cabecera";
import { useAsistente } from "@/lib/asistente-store";
import { toast } from "@/lib/toast";
import { oportunidad } from "../../__tests__/oportunidad";

beforeEach(() => useAsistente.getState().reiniciar());

describe("AccionesCabecera", () => {
  it.each([
    ["Soporte SAP S/4HANA", "Soporte SAP S/4HANA"],
    // Sin título, el expediente se nombra por su referencia.
    [null, "Licitación ES-2026-77"],
  ])("«Preguntar a la IA» abre el asistente con el expediente (título %s)", (tender_title, titulo) => {
    render(<AccionesCabecera pursuit={oportunidad({ licitacion_id: "ES-2026-77", tender_title })} />);
    fireEvent.click(screen.getByRole("button", { name: "Preguntar a la IA" }));

    const estado = useAsistente.getState();
    expect(estado.abierto).toBe(true);
    expect(estado.contexto).toEqual({ expedientes: [{ id: "ES-2026-77", titulo }], origen: "oportunidad" });
  });

  it("si el código de descarga no llega, lo dice", async () => {
    triggerDownload.mockRejectedValueOnce(new Error("Failed to load chunk"));
    render(<AccionesCabecera pursuit={oportunidad()} />);
    fireEvent.click(screen.getByRole("button", { name: "Descargar PDF" }));
    await vi.waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("No se pudo descargar el fichero", expect.anything()),
    );
  });

  it("conserva el PDF, el expediente en Detalle y el cierre", async () => {
    render(<AccionesCabecera pursuit={oportunidad({ id: 42, licitacion_id: "ES-2026-77" })} />);

    fireEvent.click(screen.getByRole("button", { name: "Descargar PDF" }));
    await vi.waitFor(() => expect(triggerDownload).toHaveBeenCalledWith("/api/v1/pursuits/42/ficha.pdf"));
    expect(screen.getByRole("link", { name: "Ver la licitación" })).toHaveAttribute("href", "/detalle?lic=ES-2026-77");
    expect(screen.getByRole("link", { name: "Cerrar la ficha" })).toHaveAttribute("href", "/oportunidades");
  });
});
