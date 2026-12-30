import { expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
import { respuesta, servir } from "@/test/respuesta-api";

import { CompanyAwards } from "../company-awards";

it("si la exportación falla avisa y deja volver a pulsar", async () => {
  const aviso = vi.spyOn(toast, "error").mockImplementation(() => "id");
  // La exportación pide páginas de 500; la tabla, de 25.
  servir((url) =>
    url.includes("limit=500")
      ? respuesta(409, { detail: "Fallo al exportar" })
      : { total: 1, limit: 25, offset: 0, items: [{ licitacion_id: "EXP-100" }] },
  );
  render(<CompanyAwards empresaId={42} scopeQuery="" />, { wrapper: conProveedores() });
  const boton = screen.getByRole("button", { name: "Exportar CSV" });
  await waitFor(() => expect(boton).toBeEnabled());
  // Un rechazo no controlado lo da por fallo el propio vitest.
  fireEvent.click(boton);
  expect(boton).toBeDisabled();

  await waitFor(() =>
    expect(aviso).toHaveBeenCalledWith("No se pudo exportar el CSV", { description: "Fallo al exportar" }),
  );
  await waitFor(() => expect(boton).toBeEnabled());
});
