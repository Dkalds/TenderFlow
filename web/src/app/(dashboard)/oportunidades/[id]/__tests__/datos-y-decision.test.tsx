/** La columna de datos y la decisión de la ficha (CU-06): lo que se edita en su sitio. */
import * as React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { Pursuit } from "@/hooks/use-pursuits";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const h = vi.hoisted(() => ({
  mutate: vi.fn(),
  licitacion: { data: undefined as unknown, isPending: false },
}));

vi.mock("@/hooks/use-pursuits", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-pursuits")>()),
  useUpdatePursuit: () => ({ mutate: h.mutate, isPending: false }),
}));
vi.mock("@/hooks/use-licitacion", () => ({ useLicitacion: () => h.licitacion }));
vi.mock("@/hooks/use-organization", () => ({
  useOrganizationMembers: () => ({ data: [{ user_id: 5, display_name: "Ana Gómez", email: null }] }),
}));

import { DecisionComite } from "../_components/decision-comite";
import { FichaDatos, type CampoDeDatos } from "../_components/ficha-datos";
import { oportunidad } from "../../__tests__/oportunidad";

// Los editores de celda llegan con `next/dynamic` al pulsar el lápiz: el primer
// import, con la máquina cargada, pasa de los 1 s por defecto de `findBy*`.
const DESCARGA = { timeout: 15_000 };

/** La ficha controla qué celda está en edición; aquí, un estado local. */
function ConEdicion({ pursuit }: { pursuit: Pursuit }) {
  const [editando, setEditando] = React.useState<CampoDeDatos | null>(null);
  return <FichaDatos pursuit={pursuit} editando={editando} onEditar={setEditando} />;
}

const pulsar = (nombre: string) => fireEvent.click(screen.getByRole("button", { name: nombre }));

beforeEach(() => {
  h.licitacion.data = { importe: 188_131, lotes: [] };
});
describe("FichaDatos — el importe de lo que se licita", () => {
  it("enseña el importe de licitación en lugar de repetir el órgano, y sin control de edición es solo lectura", () => {
    render(<FichaDatos pursuit={oportunidad()} />);
    expect(screen.getByText("Importe de licitación")).toBeInTheDocument();
    expect(screen.getByText(/188/)).toBeInTheDocument();
    // El órgano ya está en el subtítulo de la cabecera.
    expect(screen.queryByText("Órgano")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /oferta prevista/ })).not.toBeInTheDocument();
  });

  it("de una oportunidad por lote, el importe es el del lote", () => {
    h.licitacion.data = { importe: 188_131, lotes: [{ numero: "2", importe: 50_000 }] };
    render(<FichaDatos pursuit={oportunidad({ lote_id: 3, lote_numero: "2" })} />);
    expect(screen.getByText("Importe del lote 2")).toBeInTheDocument();
    expect(screen.getByText(/50/)).toBeInTheDocument();
  });

  it("si el lote ya no se publica, dice que el importe es el del expediente", () => {
    render(<FichaDatos pursuit={oportunidad({ lote_id: null, lote_numero: "3" })} />);
    expect(screen.getByText("Importe del expediente")).toBeInTheDocument();
  });

  it("sin importe publicado lo dice, no pinta un cero", () => {
    h.licitacion.data = { importe: null, lotes: [] };
    render(<FichaDatos pursuit={oportunidad()} />);
    expect(screen.getByText("Sin importe publicado")).toBeInTheDocument();
  });
});

describe("FichaDatos — el plazo de presentación", () => {
  const VENCIDO = "2024-05-02T12:00:00Z";

  it("mientras se prepara, un plazo pasado es una alarma", () => {
    render(<FichaDatos pursuit={oportunidad({ status: "preparing", tender_deadline: VENCIDO })} />);
    expect(screen.getByText("Vencido")).toBeInTheDocument();
  });

  it.each(["submitted", "won", "lost"] as const)("en «%s» dice cuándo se presentó, con el plazo de nota", (status) => {
    const submitted_at = "2024-04-30T10:00:00Z";
    render(<FichaDatos pursuit={oportunidad({ status, tender_deadline: VENCIDO, submitted_at })} />);
    expect(screen.getByText("Presentada el")).toBeInTheDocument();
    expect(screen.getByText(/^Plazo: .*2024/)).toBeInTheDocument();
    expect(screen.queryByText("Vencido")).not.toBeInTheDocument();
  });

  it("cerrada sin presentarse, el plazo es solo una fecha", () => {
    render(<FichaDatos pursuit={oportunidad({ status: "withdrawn", tender_deadline: VENCIDO })} />);
    expect(screen.getByText("Plazo de presentación")).toBeInTheDocument();
    expect(screen.queryByText("Vencido")).not.toBeInTheDocument();
    expect(screen.queryByText("Presentada el")).not.toBeInTheDocument();
  });
});

describe("FichaDatos — oferta y responsable en su celda", { timeout: 30_000 }, () => {
  it("la oferta prevista se anota en su celda, con la misma regla que el formulario", async () => {
    render(<ConEdicion pursuit={oportunidad()} />);

    pulsar("Anotar la oferta prevista");
    const campo = await screen.findByLabelText("Oferta prevista, sin IVA (€)", {}, DESCARGA);
    await waitFor(() => expect(campo).toHaveFocus());

    fireEvent.change(campo, { target: { value: "12k" } });
    pulsar("Guardar");
    expect(screen.getByRole("alert")).toHaveTextContent(/Escribe un importe en euros/);
    expect(h.mutate).not.toHaveBeenCalled();

    fireEvent.change(campo, { target: { value: "170.000" } });
    pulsar("Guardar");
    expect(h.mutate).toHaveBeenCalledWith({ offer_price_eur: 170000, expected_version: 4 }, expect.anything());
  });

  it("Escape cierra el editor sin guardar", async () => {
    render(<ConEdicion pursuit={oportunidad({ offer_price_eur: 2_080_000 })} />);
    pulsar("Editar la oferta prevista");
    fireEvent.keyDown(await screen.findByLabelText("Oferta prevista, sin IVA (€)", {}, DESCARGA), { key: "Escape" });
    expect(screen.queryByLabelText("Oferta prevista, sin IVA (€)")).not.toBeInTheDocument();
    expect(h.mutate).not.toHaveBeenCalled();
  });

  it("el responsable se asigna desde su celda", async () => {
    render(<ConEdicion pursuit={oportunidad()} />);
    pulsar("Asignar un responsable");
    const disparador = await screen.findByRole("combobox", { name: "Responsable de la oportunidad" }, DESCARGA);
    await waitFor(() => expect(disparador).toHaveFocus());

    fireEvent.keyDown(disparador, { key: "Enter" });
    fireEvent.click(await screen.findByRole("option", { name: "Ana Gómez" }));
    expect(h.mutate).toHaveBeenCalledWith({ responsible_user_id: 5, expected_version: 4 }, expect.anything());
  });

  it("quitar el responsable manda null, no el valor del desplegable", async () => {
    render(<ConEdicion pursuit={oportunidad({ responsible_user_id: 5, responsible_name: "Ana Gómez" })} />);
    pulsar("Cambiar el responsable");
    fireEvent.keyDown(await screen.findByRole("combobox", { name: "Responsable de la oportunidad" }, DESCARGA), {
      key: "Enter",
    });

    fireEvent.click(await screen.findByRole("option", { name: "Sin asignar" }));
    expect(h.mutate).toHaveBeenCalledWith({ responsible_user_id: null, expected_version: 4 }, expect.anything());
  });
});

describe("DecisionComite", () => {
  const motivar = (value: string) =>
    fireEvent.change(screen.getByLabelText("Motivo de la decisión"), { target: { value } });
  /** Llega en su propio trozo: hasta entonces el botón está, pero desactivado. */
  const decidirYa = async () => {
    await waitFor(() => expect(screen.getByRole("button", { name: "Decidir ya" })).toBeEnabled());
    pulsar("Decidir ya");
  };

  it("antes de «Decisión» es una línea, y también se puede decidir ya: el GO salta a preparar la oferta", async () => {
    render(<DecisionComite pursuit={oportunidad()} />);
    expect(screen.getByText(/Se toma en la fase «Decisión»/)).toBeInTheDocument();
    expect(screen.queryByText("Sin decidir todavía.")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "GO" })).not.toBeInTheDocument();

    await decidirYa();
    pulsar("GO");
    motivar("Encaja con la práctica");
    pulsar("Guardar decisión");

    expect(h.mutate).toHaveBeenCalledWith(
      { status: "preparing", decision: "go", decision_reason: "Encaja con la práctica", expected_version: 4 },
      expect.anything(),
    );
  });

  it.each([
    ["sin_capacidad", "Sin capacidad"],
    // El motivo de la decisión dice lo que se pulsó, no el nombre del informe.
    ["no_presentada", "Se nos pasó"],
  ])("en un NO-GO basta con marcar la causa (%s)", async (codigo, etiqueta) => {
    render(<DecisionComite pursuit={oportunidad({ status: "qualifying" })} />);
    await decidirYa();
    pulsar("NO-GO");
    pulsar(etiqueta);
    pulsar("Guardar decisión");

    expect(h.mutate).toHaveBeenCalledWith(
      expect.objectContaining({ outcome_reason_code: codigo, decision_reason: etiqueta }),
      expect.anything(),
    );
  });

  it("y el NO-GO anticipado la retira", async () => {
    render(<DecisionComite pursuit={oportunidad({ status: "qualifying" })} />);
    await decidirYa();
    pulsar("NO-GO");
    // «Otro» no explica nada: es la única causa que pide el motivo escrito.
    pulsar("Otro");
    expect(screen.getByRole("button", { name: "Guardar decisión" })).toBeDisabled();
    expect(screen.getByText(/escribe el motivo para poder guardar/)).toBeInTheDocument();
    motivar("Fuera de perímetro");
    pulsar("Guardar decisión");

    expect(h.mutate).toHaveBeenCalledWith(
      {
        status: "withdrawn",
        outcome: "cancelled",
        outcome_reason_code: "otro",
        decision: "no_go",
        decision_reason: "Fuera de perímetro",
        expected_version: 4,
      },
      expect.anything(),
    );
  });

  it("en «Decisión» se decide ahí mismo", () => {
    render(<DecisionComite pursuit={oportunidad({ status: "go_no_go" })} />);
    expect(screen.getByRole("button", { name: "GO" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "NO-GO" })).toBeInTheDocument();
  });

  it("después, se lee con su motivo", () => {
    render(
      <DecisionComite pursuit={oportunidad({ status: "preparing", decision: "go", decision_reason: "Encaja" })} />,
    );
    expect(screen.getByText("Encaja")).toBeInTheDocument();
    expect(screen.getByText(/«Editar todos los campos»/)).toBeInTheDocument();
  });
});
