import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { Pursuit } from "@/hooks/use-pursuits";
import { ApiError } from "@/lib/api-client";
import { RevisionOferta } from "../_components/revision-oferta";
import { oportunidad } from "../../__tests__/oportunidad";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const { revision } = vi.hoisted(() => ({
  revision: {
    guardar: vi.fn(),
    pedido: vi.fn(),
    escribe: true,
    extra: {} as object,
    error: null as Error | null,
    sinControl: null as Error | null,
  },
}));
vi.mock("@/hooks/use-organization", () => ({
  usePuedeEscribir: () => revision.escribe,
  useOrganizationMembers: () => ({ data: [] }),
}));
vi.mock("@/hooks/use-pursuit-kit", () => ({
  useControlOferta: (...args: unknown[]) => {
    revision.pedido(...args);
    return {
      consulta: {
        error: revision.sinControl,
        data: revision.sinControl
          ? undefined
          : {
              revision: 3,
              huella: "a".repeat(64),
              bloqueos: ["Falta precio"],
              avisos: [],
              revisar: true,
              adjuntos: [{ id: 8, nombre: "oferta.pdf" }],
              historial: [],
              ...revision.extra,
            },
      },
      guardar: { mutate: revision.guardar, error: revision.error },
    };
  },
}));

beforeEach(() => {
  Object.assign(revision, { escribe: true, extra: {}, error: null, sinControl: null });
});

describe("Revisión de oferta", () => {
  const alternar = vi.fn();
  const control = (status: Pursuit["status"] = "preparing", abierta = true) => (
    <RevisionOferta pursuit={oportunidad({ status })} abierta={abierta} onAlternar={alternar} />
  );

  it("no traslada la comprobación de firma a otra versión", () => {
    render(control());
    const version = screen.getByRole("combobox");
    const firma = screen.getByLabelText(/comprobado la firma/);
    fireEvent.change(version, { target: { value: "8" } });
    fireEvent.click(firma);
    expect(firma).toBeChecked();
    fireEvent.change(version, { target: { value: "" } });
    expect(firma).not.toBeChecked();
  });

  it("confirma la versión que se ha revisado sin confundir cero y ausencia", () => {
    render(control());
    expect(screen.getByRole("status")).toHaveTextContent("Ha cambiado la oferta");
    fireEvent.change(screen.getByLabelText("Horas de preventa"), { target: { value: "0" } });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "8" } });
    fireEvent.click(screen.getByLabelText(/comprobado la firma/));
    fireEvent.change(screen.getByLabelText(/Excepción/), { target: { value: "Importe en el anexo" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirmar revisión" }));
    expect(revision.guardar).toHaveBeenCalledWith(
      {
        confirmar: true,
        doble: false,
        segunda: false,
        evidencias: {},
        supuesto: null,
        revision: 3,
        huella: "a".repeat(64),
        oferta_id: 8,
        justificante_id: null,
        horas: 0,
        coste_eur: null,
        coste_real_eur: null,
        firma: true,
        excepcion: "Importe en el anexo",
      },
      expect.anything(),
    );
  });

  it("plegada, dice que no se pudo comprobar si el control falla", () => {
    revision.sinControl = new Error("500");
    const { rerender } = render(control("preparing", false));
    expect(screen.getByText(/No se pudo comprobar la revisión/)).toBeInTheDocument();
    // Fuera de preparación y presentada el control no se pide: no hay nada que avisar.
    rerender(control("qualifying", false));
    expect(screen.queryByText(/No se pudo comprobar la revisión/)).not.toBeInTheDocument();
    expect(revision.pedido).toHaveBeenLastCalledWith(expect.anything(), false);
  });

  it("lo escrito sobrevive al cambio de fase", () => {
    const { rerender } = render(control("go_no_go"));
    fireEvent.change(screen.getByLabelText("Horas de preventa"), { target: { value: "12" } });
    rerender(control());
    expect(screen.getByLabelText("Horas de preventa")).toHaveValue(12);
  });

  it("permite consultar, pero no confirmar, con rol de lectura", () => {
    revision.escribe = false;
    render(control());
    expect(screen.getByLabelText("Horas de preventa")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Confirmar revisión" })).not.toBeInTheDocument();
  });

  it("si la API rechaza la revisión, dice qué falta y no un aviso de filtros", () => {
    revision.error = new ApiError(422, "Comprueba la firma y marca su casilla.", undefined, "PUT /kit/control");
    render(control());
    expect(screen.getByText("Comprueba la firma y marca su casilla.")).toBeInTheDocument();
    expect(screen.queryByText(/filtro/)).not.toBeInTheDocument();
  });

  it("el historial nombra requisitos y archivos, también los que ya no están", () => {
    revision.extra = {
      requisitos: [{ clave: "0:deuc", nombre: "DEUC", sobre: "sobre_a" }],
      historial: [
        {
          revision: 3,
          created_at: "2026-10-01T10:00:00Z",
          confirmada: true,
          firma: true,
          oferta_id: 8,
          justificante_id: 5,
          evidencias: { "0:deuc": 8, "3:memoria-técnica": 5 },
        },
      ],
    };
    render(control());
    fireEvent.click(screen.getByText(/Historial de revisiones/));
    expect(screen.getByText("DEUC: oferta.pdf · #8")).toBeInTheDocument();
    expect(screen.getByText("memoria técnica: archivo no disponible · #5")).toBeInTheDocument();
    expect(screen.getByText(/oferta: oferta\.pdf · #8 · justificante: archivo no disponible · #5/)).toBeInTheDocument();
  });

  it("con doble revisión pendiente, validar como segunda persona no es lo mismo que reiniciarla", () => {
    revision.extra = {
      pendiente_segunda: true,
      revisar: false,
      historial: [{ revision: 3, created_at: "2026-10-01T10:00:00Z", confirmada: true, doble: true, evidencias: {} }],
    };
    render(control());
    expect(screen.getByRole("status")).toHaveTextContent("Pendiente de revisión por otra persona");
    // Una vez exigida no se quita. Y una casilla deshabilitada no viaja en el
    // formulario: `doble` tiene que salir de la última revisión.
    const casilla = screen.getByLabelText("Exigir dos revisores distintos");
    expect(casilla).toBeChecked();
    expect(casilla).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Validar como segunda persona" }));
    expect(revision.guardar).toHaveBeenLastCalledWith(
      expect.objectContaining({ confirmar: true, segunda: true, doble: true }),
      expect.anything(),
    );
    fireEvent.click(screen.getByRole("button", { name: "Reiniciar revisión" }));
    expect(revision.guardar).toHaveBeenLastCalledWith(
      expect.objectContaining({ confirmar: true, segunda: false, doble: true }),
      expect.anything(),
    );
  });

  it("plegada, dice cómo está la revisión y qué la bloquea", () => {
    render(control("preparing", false));
    const fila = screen.getByRole("button", {
      name: /Control de entrega y preventa.*Ha cambiado la oferta/,
    });
    expect(fila).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText(/Un bloqueo.*Falta precio/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Horas de preventa")).not.toBeInTheDocument();
    fireEvent.click(fila);
    expect(alternar).toHaveBeenCalledWith(true);
  });
});
