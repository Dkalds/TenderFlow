import { describe, expect, it } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Diferido, type MontajeDiferido, useMontajeDiferido } from "@/components/ui/carga-diferida";

function Real(montaje: MontajeDiferido) {
  const { disparador, abiertoAlMontar } = useMontajeDiferido(montaje);
  return (
    <button ref={disparador} type="button" data-abierto={String(abiertoAlMontar)} data-con={montaje.abrirAlMontar}>
      real
    </button>
  );
}

const cargar = () => Promise.resolve(Real);

function montar(abreCon: "pulsar" | "clic" = "pulsar") {
  const disparador = (eventos: object) => (
    <button type="button" {...eventos}>
      provisional
    </button>
  );
  render(<Diferido cargar={cargar} props={{}} abreCon={abreCon} disparador={disparador} />);
  return screen.getByRole("button", { name: "provisional" });
}
const real = () => screen.findByRole("button", { name: "real" });

/** Lo que se hace con el disparador provisional antes de que llegue el módulo real no se pierde. */
describe("Diferido", () => {
  it("abrir con el teclado antes de que llegue lo monta abierto, y dice con qué", async () => {
    fireEvent.keyDown(montar(), { key: "ArrowDown" });
    expect(await real()).toHaveAttribute("data-abierto", "true");
    expect(await real()).toHaveAttribute("data-con", "teclado");
  });

  it("un menú abre al pulsar con el puntero", async () => {
    fireEvent.pointerDown(montar(), { button: 0 });
    expect(await real()).toHaveAttribute("data-con", "puntero");
  });

  it("un popover no abre al pulsar, sino con el clic", async () => {
    const provisional = montar("clic");
    fireEvent.pointerDown(provisional, { button: 0 });
    fireEvent.click(provisional, { detail: 1 });
    expect(await real()).toHaveAttribute("data-con", "puntero");
  });

  it("si llega con el botón apretado, espera al clic en vez de perderlo", async () => {
    const provisional = montar("clic");
    fireEvent.pointerEnter(provisional);
    fireEvent.pointerDown(provisional, { button: 0 });
    await act(async () => void (await cargar()));
    expect(provisional).toBeInTheDocument();
    fireEvent.click(provisional, { detail: 1 });
    expect(await real()).toHaveAttribute("data-con", "puntero");
  });

  it("lo mismo con el Espacio, que hace clic al soltarlo", async () => {
    const provisional = montar("clic");
    act(() => provisional.focus());
    fireEvent.keyDown(provisional, { key: " " });
    await act(async () => void (await cargar()));
    expect(provisional).toBeInTheDocument();
    fireEvent.click(provisional, { detail: 0 });
    expect(await real()).toHaveAttribute("data-con", "teclado");
  });

  it("si se suelta fuera, no abre", async () => {
    const provisional = montar("clic");
    fireEvent.pointerDown(provisional, { button: 0 });
    fireEvent.pointerEnter(provisional);
    fireEvent.pointerLeave(provisional);
    expect(await real()).toHaveAttribute("data-abierto", "false");
  });

  /** Dos con la misma descarga en vuelo, como los menús de dos tarjetas. */
  function montarDos() {
    const { promise, resolve } = Promise.withResolvers<typeof Real>();
    const pendiente = () => promise;
    const uno = (nombre: string) => (
      <Diferido
        cargar={pendiente}
        props={{}}
        abreCon="pulsar"
        disparador={(eventos) => (
          <button type="button" {...eventos}>
            {nombre}
          </button>
        )}
      />
    );
    render(
      <>
        {uno("A")}
        {uno("B")}
      </>,
    );
    const [a, b] = [screen.getByRole("button", { name: "A" }), screen.getByRole("button", { name: "B" })];
    return { a, b, resolve };
  }
  const abiertos = async () =>
    (await screen.findAllByRole("button", { name: "real" })).map((boton) => boton.dataset.abierto);

  it("con el puntero, solo se abre la última que se pulsó", async () => {
    const { a, b, resolve } = montarDos();
    fireEvent.pointerDown(a, { button: 0 });
    fireEvent.pointerDown(b, { button: 0 });
    await act(async () => resolve(Real));
    expect(await abiertos()).toEqual(["false", "true"]);
  });

  it("insistir en la misma no la anula", async () => {
    const { a, resolve } = montarDos();
    fireEvent.pointerDown(a, { button: 0 });
    fireEvent.pointerDown(a, { button: 0 });
    await act(async () => resolve(Real));
    expect(await abiertos()).toEqual(["true"]);
  });

  it("con el teclado, tampoco se abre la que se dejó atrás", async () => {
    const { a, b, resolve } = montarDos();
    for (const boton of [a, b]) {
      act(() => boton.focus());
      fireEvent.keyDown(boton, { key: "Enter" });
    }
    await act(async () => resolve(Real));
    expect(await abiertos()).toEqual(["false", "true"]);
  });

  it("si la descarga falla, el siguiente gesto la repite pero no la abre solo", async () => {
    const cargas = [Promise.reject(new Error("sin red")), Promise.resolve(Real)];
    const disparador = (eventos: object) => (
      <button type="button" {...eventos}>
        provisional
      </button>
    );
    const repetir = () => cargas.shift()!;
    render(<Diferido cargar={repetir} props={{}} abreCon="pulsar" disparador={disparador} />);
    const provisional = screen.getByRole("button", { name: "provisional" });
    await act(async () => void fireEvent.pointerDown(provisional, { button: 0 }));
    fireEvent.pointerEnter(provisional);
    expect(await real()).toHaveAttribute("data-abierto", "false");
  });

  it("si el provisional tenía el foco, lo recoge el real", async () => {
    const provisional = montar();
    act(() => provisional.focus());
    const boton = await real();
    expect(boton).toHaveAttribute("data-abierto", "false");
    // El foco lo pasa un efecto posterior al montaje.
    await waitFor(() => expect(boton).toHaveFocus());
  });
});
