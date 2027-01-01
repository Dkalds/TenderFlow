import { expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";

import { conAmbito } from "@/test/con-ambito";
import { respuesta, servir } from "@/test/respuesta-api";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { vencimiento } from "@/app/(dashboard)/competencia/__tests__/competidores-fixtures";
import type { AlcanceEmpresa } from "@/app/(dashboard)/competencia/_hooks/use-alcance-empresa";

import { CompanyVencimientos } from "../company-vencimientos";

const pintar = () =>
  render(<CompanyVencimientos ids={[7]} alcance={{ historico: false } as AlcanceEmpresa} />, {
    wrapper: conAmbito(""),
  });

it("los ordena por fecha, avisa de las estimadas y enseña ocho hasta que se piden todos", async () => {
  // La API los manda por importe: aquí manda la fecha en la que hay que moverse.
  const items = Array.from({ length: 10 }, (_, i) =>
    vencimiento({
      licitacion_id: `L${i}`,
      organo_contratacion: `Organismo ${i}`,
      fecha_fin_efectiva: `2030-${String(10 - i).padStart(2, "0")}-01`,
      fecha_fin_origen: i ? "real" : "estimada",
    }),
  );
  servir(() => ({ items }));
  pintar();

  const lista = within(await screen.findByRole("list"));
  expect(screen.getByRole("heading", { name: /^En 12 meses se le acaban 10 contratos: 5/ })).toBeInTheDocument();
  expect(screen.getByText("Las fechas estimadas salen de la duración de cada contrato.")).toBeInTheDocument();
  expect(lista.getAllByRole("listitem")).toHaveLength(8);
  expect(lista.getAllByRole("listitem")[0]).toHaveTextContent("Organismo 9");

  fireEvent.click(screen.getByRole("button", { name: "Ver los 10" }));
  expect(lista.getAllByRole("listitem")).toHaveLength(10);
});

it("un acuerdo marco se distingue, y dos lotes de un expediente son dos renglones", async () => {
  const errores = vi.spyOn(console, "error").mockImplementation(() => {});
  const lote = vencimiento({ licitacion_id: "L1" });
  servir(() => ({ items: [lote, lote, { ...lote, licitacion_id: "L2", sistema_contratacion: "marco" }] }));
  pintar();

  const lista = within(await screen.findByRole("list"));
  expect(screen.getByRole("heading", { name: /^En 12 meses se le acaban 2 contratos: 1/ })).toBeInTheDocument();
  expect(lista.getAllByRole("listitem")).toHaveLength(3);
  expect(lista.getAllByText("Acuerdo marco")).toHaveLength(1);
  // React avisa por consola de una clave repetida.
  expect(errores).not.toHaveBeenCalled();
  errores.mockRestore();
});

it("dice cuándo no hay ninguno, y cuándo no se sabe", async () => {
  servir(() => ({ items: [] }));
  const { unmount } = pintar();
  expect(await screen.findByText("Ningún contrato vence en 12 meses")).toBeInTheDocument();
  unmount();

  servir(() => respuesta(500, { detail: "caído" }));
  pintar();
  expect(await screen.findByText("No se pudieron cargar los vencimientos")).toBeInTheDocument();
});
