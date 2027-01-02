/**
 * Importar tu empresa con un panel a medio editar: guardar después no borra lo
 * importado, y lo que se quitó a mano no vuelve.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { conProveedores } from "@/test/proveedores";
import { cuerpos, respuesta, servir } from "@/test/respuesta-api";
import { useImportarEmpresa } from "../../_hooks/use-importar-empresa";
import { EditorCapacidad } from "../empresa/editor-capacidad";
import { EditorNifs } from "../empresa/editor-nifs";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/hooks/use-organization", () => ({ useActiveOrganizationId: () => 7 }));

const referencia = (organo: string, anio: number) => ({
  organo,
  anio,
  importe_eur: 90_000,
  tecnologia: null,
  expediente_id: null,
});
const NIF = "B12345678"; // pragma: allowlist secret
const NIF_IMPORTADO = "A87654321"; // pragma: allowlist secret

function Importar() {
  const importar = useImportarEmpresa();
  const propuesta = {
    nif: NIF_IMPORTADO,
    tecnologias: [],
    cpvs: [],
    ccaas: [],
    referencias: [referencia("SESCAM", 2025)],
  };
  return <button onClick={() => importar.mutate(propuesta)}>Importar</button>;
}

/** Un editor y la importación, contra una API que recuerda lo que se le guarda, salvo en `rechaza`. */
function pintar(editor: React.ReactNode, rechaza?: string) {
  const guardado: Record<string, object> = {
    nifs: { nifs: [{ nif: NIF, razon_social: "Acme", principal: true }] },
    capabilities: { referencias: [referencia("AEAT", 2024), referencia("SEPE", 2023)] },
  };
  const api = servir((url, metodo, init) => {
    const recurso = url.split("/").at(-1)!;
    if (metodo === "PUT" && recurso === rechaza) return respuesta(422, { detail: "Demasiadas referencias" });
    if (metodo === "PUT") guardado[recurso] = JSON.parse(String(init!.body)) as object;
    return { organization_id: 7, ...guardado[recurso] };
  });
  render(
    <>
      <Importar />
      {editor}
    </>,
    { wrapper: conProveedores() },
  );
  const ultimo = () => cuerpos(api, "PUT").at(-1);
  return { api, ultimo };
}
const NIFS = <EditorNifs organizationId={7} canManage onGuardado={vi.fn()} />;
const CONTRATOS = <EditorCapacidad organizationId={7} familia="referencias" onGuardado={vi.fn()} />;
const pulsar = (nombre: string) => fireEvent.click(screen.getByRole("button", { name: nombre }));

it.each([
  ["entera", undefined],
  ["a medias, porque falla la capacidad", "capabilities"],
])("los NIF guardados con un borrador abierto llevan también el importado: %s", async (_caso, rechaza) => {
  const { api, ultimo } = pintar(NIFS, rechaza);
  fireEvent.change(await screen.findByLabelText("Razón social"), { target: { value: "Acme SL" } });
  pulsar("Importar");
  expect(await screen.findByDisplayValue(NIF_IMPORTADO)).toBeInTheDocument();

  const antes = cuerpos(api, "PUT").length;
  pulsar("Guardar");
  await waitFor(() => expect(cuerpos(api, "PUT")).toHaveLength(antes + 1));
  expect(ultimo()).toEqual({
    nifs: [
      { nif: NIF, razon_social: "Acme SL", principal: true },
      { nif: NIF_IMPORTADO, razon_social: null, principal: false },
    ],
  });
});

it("escrito a mano el mismo NIF que se importa, no se guarda dos veces", async () => {
  const { api, ultimo } = pintar(NIFS);
  await screen.findByDisplayValue(NIF);
  pulsar("Añadir NIF");
  fireEvent.change(screen.getAllByLabelText("NIF / CIF")[1], { target: { value: "a-87.654.321" } });
  pulsar("Importar");
  await waitFor(() => expect(cuerpos(api, "PUT")).toHaveLength(2));

  pulsar("Guardar");
  await waitFor(() => expect(cuerpos(api, "PUT")).toHaveLength(3));
  expect(ultimo()).toHaveProperty("nifs.length", 2);
});

it("las referencias guardadas con un borrador abierto llevan las importadas y no la que se quitó", async () => {
  const { api, ultimo } = pintar(CONTRATOS);
  await screen.findByDisplayValue("SEPE");
  pulsar("Quitar fila 2 de contratos");
  pulsar("Importar");
  expect(await screen.findByDisplayValue("SESCAM")).toBeInTheDocument();

  const antes = cuerpos(api, "PUT").length;
  pulsar("Guardar");
  await waitFor(() => expect(cuerpos(api, "PUT")).toHaveLength(antes + 1));
  expect(ultimo()).toHaveProperty("referencias", [referencia("AEAT", 2024), referencia("SESCAM", 2025)]);
});
