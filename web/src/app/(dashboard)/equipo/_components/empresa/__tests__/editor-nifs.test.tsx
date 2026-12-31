/** Los NIF de la organización: sin razón social, se pide para reconocer la empresa. */
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { conProveedores } from "@/test/proveedores";
import { servir } from "@/test/respuesta-api";
import { EditorNifs } from "../editor-nifs";

it.each([
  ["sin razón social y sin ficha, sí", null, null, 1],
  ["con razón social, no", "Acme SL", null, 0],
  ["sin razón social y con una ficha enlazada, también", null, 9, 1],
  ["con razón social y ficha, no", "Acme SL", 9, 0],
])("pide la razón social para reconocer la empresa: %s", async (_caso, razon_social, empresa_id, veces) => {
  const fila = { id: 1, nif: "B12345674", razon_social, principal: true, empresa_id }; // pragma: allowlist secret
  servir(() => ({ organization_id: 7, nifs: [fila] }));
  render(<EditorNifs organizationId={7} canManage onGuardado={vi.fn()} />, { wrapper: conProveedores() });

  expect(await screen.findByLabelText("NIF / CIF")).toHaveValue(fila.nif);
  expect(screen.queryAllByText(/Añade la razón social/)).toHaveLength(veces);
});
