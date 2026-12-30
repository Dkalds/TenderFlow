import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const mutate = vi.fn();
vi.mock("@/hooks/use-webhooks", () => ({
  useWebhookEventTypes: () => ({ data: ["pursuit.created", "pursuit.updated"] }),
  useCreateWebhook: () => ({ mutate, isPending: false }),
}));

import { CreateForm } from "../create-form";

afterEach(() => mutate.mockReset());

const nombre = () => screen.getByLabelText("Nombre del webhook");
const url = () => screen.getByLabelText("URL de destino");

function crear(valorNombre: string, valorUrl: string) {
  const onCreated = vi.fn();
  render(<CreateForm organizationId={7} onCreated={onCreated} />);
  fireEvent.change(nombre(), { target: { value: valorNombre } });
  fireEvent.change(url(), { target: { value: valorUrl } });
  fireEvent.click(screen.getByRole("button", { name: /Crear/ }));
  return onCreated;
}

describe("CreateForm (webhooks)", () => {
  it("vacío no crea nada y cada error queda enlazado a su campo", async () => {
    crear("", "");

    expect(await screen.findByText("Escribe un nombre.")).toHaveAttribute("id", "webhook-name-error");
    expect(screen.getByText("Escribe la URL de destino.")).toHaveAttribute("id", "webhook-url-error");
    expect(nombre()).toHaveAttribute("aria-describedby", "webhook-name-error");
    expect(url()).toHaveAttribute("aria-invalid", "true");
    expect(mutate).not.toHaveBeenCalled();
  });

  it("una URL que no es https se para en cliente, como la pararía el backend", async () => {
    crear("Slack", "http://hooks.example.test/x");

    expect(await screen.findByText("La URL debe empezar por https://")).toBeInTheDocument();
    expect(nombre()).not.toHaveAttribute("aria-invalid");
    expect(mutate).not.toHaveBeenCalled();
  });

  it('sin eventos elegidos pide todos ("*") y entrega el secreto al crear', async () => {
    mutate.mockImplementation(
      (_body, opciones: { onSuccess: (r: { secret: string }) => void }) => opciones.onSuccess({ secret: "s3cr3t" }), // pragma: allowlist secret
    );
    const onCreated = crear(" Slack ", " https://hooks.example.test/x ");

    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith(
        {
          name: "Slack",
          url: "https://hooks.example.test/x",
          event_types: ["*"],
          formato: "json",
          organization_id: 7,
        },
        expect.anything(),
      ),
    );
    expect(onCreated).toHaveBeenCalledWith("s3cr3t");
    await waitFor(() => expect(nombre()).toHaveValue(""));
  });
});
