import { expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
import { pedidas, respuesta, servir } from "@/test/respuesta-api";

import { CompanyAwards } from "../company-awards";

const pintar = (organo = "") =>
  render(
    <CompanyAwards
      empresaId={42}
      scopeQuery="ccaa=Madrid"
      titulo="Sus 30 contratos"
      organo={organo}
      onOrgano={() => undefined}
    />,
    { wrapper: conProveedores() },
  );

it("si la exportación falla avisa y deja volver a pulsar", async () => {
  const aviso = vi.spyOn(toast, "error").mockImplementation(() => "id");
  // La exportación pide páginas de 500; la tabla, de 25.
  servir((url) =>
    url.includes("limit=500")
      ? respuesta(409, { detail: "Fallo al exportar" })
      : { total: 1, limit: 25, offset: 0, items: [{ licitacion_id: "EXP-100" }] },
  );
  pintar();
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

const PAGINA = {
  total: 30,
  limit: 25,
  offset: 0,
  items: Array.from({ length: 25 }, (_, i) => ({ licitacion_id: `EXP-${i}`, titulo: `Contrato ${i}` })),
};

it("enseña los primeros, se abre entera y se pasa de página", async () => {
  const api = servir(() => PAGINA);
  pintar();
  expect(await screen.findByText("9 de 30 contratos")).toBeInTheDocument();
  expect(screen.queryByText("Contrato 9")).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Ver los 30 contratos" }));
  expect(screen.getAllByText("Contrato 9").length).toBeGreaterThan(0);
  expect(screen.getByText("Del 1 al 25 de 30")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Anterior" })).toBeDisabled();

  fireEvent.click(screen.getByRole("button", { name: "Siguiente" }));
  expect(await screen.findByText("Del 26 al 30 de 30")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Siguiente" })).toBeDisabled();
  expect(pedidas(api).at(-1)).toMatch(/ccaa=Madrid.*offset=25/);
});

it("el organismo que llega del mapa filtra la lista y la abre", async () => {
  const api = servir(() => PAGINA);
  pintar("Aena");
  expect(await screen.findByText("Del 1 al 25 de 30")).toBeInTheDocument();
  expect(pedidas(api)[0]).toContain("organo=Aena");
  // Filtrada no se puede recoger: para eso se borra el filtro.
  expect(screen.queryByRole("button", { name: "Ver menos" })).not.toBeInTheDocument();
});
