/** La escalera de permisos solo promete lo que un rol de la organización abre. */
import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { MatrizPermisos } from "../matriz-permisos";

it("no promete Ops, que es de la administración de la plataforma, y sí Dirección e Integraciones", () => {
  render(<MatrizPermisos />);

  expect(document.body).not.toHaveTextContent(/Ops|feature flags|Cola de errores/i);
  expect(screen.getByText("Ver Dirección")).toBeInTheDocument();
  expect(screen.getByText("Claves de API, webhooks e integraciones")).toBeInTheDocument();
  expect(screen.getByText("Traspasar o borrar la organización")).toBeInTheDocument();
});
