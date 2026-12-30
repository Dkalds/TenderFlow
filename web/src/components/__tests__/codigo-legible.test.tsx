/** El código CODICE legible: la etiqueta y la ayuda salen de `/meta/filters`, no de una copia local. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { conProveedores } from "@/test/proveedores";
import { apiResponde } from "@/test/respuesta-api";

const { registrarEvento } = vi.hoisted(() => ({ registrarEvento: vi.fn() }));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento,
}));

import { CodigoLegible } from "@/components/codigo-legible";

const pintar = (codigo: string) =>
  render(<CodigoLegible familia="procedimiento" codigo={codigo} />, { wrapper: conProveedores() });

beforeEach(() => {
  window.history.replaceState(null, "", "/radar");
  apiResponde(200, {
    procedimiento: [{ codigo: "1", etiqueta: "Abierto", descripcion: "Cualquier empresa puede presentar oferta." }],
  });
});

afterEach(() => vi.unstubAllGlobals());

describe("CodigoLegible", () => {
  it("pinta la etiqueta del catálogo; abrir su ayuda se mide una sola vez y sin el término", async () => {
    pintar("01");
    expect(await screen.findByText("Abierto")).toBeInTheDocument();

    const ayuda = screen.getByRole("button", { name: "Qué es Abierto" });
    fireEvent.focus(ayuda);
    await waitFor(() => expect(registrarEvento).toHaveBeenCalledTimes(1));
    expect(registrarEvento).toHaveBeenCalledWith("espacio_abierto", {
      espacio: "radar",
      origen: "glosario",
      glosario_abierto: "si",
    });

    fireEvent.blur(ayuda);
    fireEvent.focus(ayuda);
    expect(registrarEvento).toHaveBeenCalledTimes(1);
  });

  it("un código desconocido se ve tal cual con el aviso de no catalogado", async () => {
    pintar("77");
    expect(await screen.findByText("(código no catalogado)")).toBeInTheDocument();
    expect(screen.getByText("77")).toBeInTheDocument();
  });
});
