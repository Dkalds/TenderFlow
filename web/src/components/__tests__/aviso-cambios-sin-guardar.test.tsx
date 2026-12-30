import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { AvisoCambiosSinGuardar } from "@/components/aviso-cambios-sin-guardar";
import { irA, router } from "@/test/navegacion-superficial";

/**
 * Salir por un enlace de la consola no recarga la página, así que el
 * `beforeunload` del navegador no salta y se perdería lo tecleado: ese clic se
 * para a preguntar, y ninguno de los que no pierden nada.
 */

function renderConEnlaces(activo: boolean) {
  irA("/mi-perfil");
  render(
    <>
      <AvisoCambiosSinGuardar activo={activo} />
      <a href="/radar?tecnologia=SAP">Radar</a>
      <a href="/mi-perfil?vista=otra">Otra vista</a>
      <a href="https://example.test/fuera">Fuera</a>
      <a href="/radar" target="_blank" rel="noreferrer">
        En otra pestaña
      </a>
    </>,
  );
}

/**
 * Pulsa el enlace y devuelve si el aviso canceló la navegación. El oyente de
 * burbujeo cancela lo que quede: jsdom no navega y lo escribiría en la salida.
 */
function pulsar(nombre: string, init: MouseEventInit = {}): boolean {
  let cancelado = false;
  const alFinal = (evento: Event) => {
    cancelado = evento.defaultPrevented;
    evento.preventDefault();
  };
  document.addEventListener("click", alFinal, { once: true });
  fireEvent.click(screen.getByRole("link", { name: nombre }), { button: 0, ...init });
  return cancelado;
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("AvisoCambiosSinGuardar", () => {
  it.each([
    ["«Seguir editando» no navega", "Seguir editando", []],
    ["«Salir sin guardar» va adonde apuntaba, con su query", "Salir sin guardar", [["/radar?tecnologia=SAP"]]],
  ])("con cambios, un enlace a otra pantalla se para a preguntar: %s", (_caso, boton, navegaciones) => {
    renderConEnlaces(true);

    expect(pulsar("Radar")).toBe(true);
    expect(screen.getByRole("dialog", { name: "Tienes cambios sin guardar" })).toBeInTheDocument();
    expect(router.push).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: boton }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(vi.mocked(router.push).mock.calls).toEqual(navegaciones);
  });

  it("sin cambios no se mete en ningún clic", () => {
    renderConEnlaces(false);

    expect(pulsar("Radar")).toBe(false);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it.each([
    ["otra vista de la misma pantalla", "Otra vista", {}],
    ["otra pestaña, por atributo", "En otra pestaña", {}],
    ["otra pestaña, con Ctrl", "Radar", { ctrlKey: true }],
    ["otra pestaña, con ⌘", "Radar", { metaKey: true }],
    ["fuera de la consola: de esa recarga avisa el navegador", "Fuera", {}],
  ])("con cambios no pregunta por lo que no los pierde: %s", (_caso, enlace, init) => {
    renderConEnlaces(true);

    expect(pulsar(enlace, init)).toBe(false);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("con cambios pide confirmación al cerrar o recargar la pestaña, y deja de pedirla sin ellos", () => {
    // `dispatchEvent` devuelve `false` si alguien canceló el evento.
    const cierraSinPreguntar = () => window.dispatchEvent(new Event("beforeunload", { cancelable: true }));
    const { rerender } = render(<AvisoCambiosSinGuardar activo />);
    expect(cierraSinPreguntar()).toBe(false);

    rerender(<AvisoCambiosSinGuardar activo={false} />);
    expect(cierraSinPreguntar()).toBe(true);
  });
});
