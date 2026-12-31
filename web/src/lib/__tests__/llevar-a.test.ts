import { cleanup, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cuandoEste, llevarA, useSaltoAlPerfil } from "../llevar-a";

/**
 * El salto a un panel de la ficha desplaza solo su contenedor con scroll: con
 * `scrollIntoView` se desplazaba también el documento y la cabecera de la
 * ficha se salía de la pantalla.
 */
function montar() {
  document.body.innerHTML =
    '<div id="scroll" style="overflow-y: auto"><section id="destino" tabindex="-1">panel</section></div>';
  const contenedor = document.getElementById("scroll") as HTMLElement;
  const destino = document.getElementById("destino") as HTMLElement;
  // jsdom no maqueta: se le dan las medidas de un contenedor que desborda.
  Object.defineProperty(contenedor, "scrollHeight", { value: 2000 });
  Object.defineProperty(contenedor, "clientHeight", { value: 600 });
  contenedor.scrollTop = 100;
  contenedor.getBoundingClientRect = () => ({ top: 266 }) as DOMRect;
  destino.getBoundingClientRect = () => ({ top: 866 }) as DOMRect;
  const scrollTo = vi.fn();
  contenedor.scrollTo = scrollTo as typeof contenedor.scrollTo;
  return { destino, scrollTo };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("llevarA", () => {
  it("desplaza el contenedor hasta el panel, con aire, y le da el foco", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    const { destino, scrollTo } = montar();
    const scrollDelDocumento = vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);

    llevarA("destino");

    expect(scrollTo).toHaveBeenCalledWith({ top: 100 + (866 - 266) - 16, behavior: "smooth" });
    expect(document.activeElement).toBe(destino);
    expect(scrollDelDocumento).not.toHaveBeenCalled();
  });

  it("con movimiento reducido salta sin animar", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    const { scrollTo } = montar();

    llevarA("destino");

    expect(scrollTo).toHaveBeenCalledWith(expect.objectContaining({ behavior: "auto" }));
  });

  it("sin el panel en la página no hace nada", () => {
    expect(() => llevarA("no-existe")).not.toThrow();
  });

  it("descuenta lo que tapa una barra pegada arriba", () => {
    const { scrollTo } = montar();
    (document.getElementById("scroll") as HTMLElement).style.scrollPaddingTop = "64px";
    llevarA("destino");
    expect(scrollTo).toHaveBeenCalledWith(expect.objectContaining({ top: 100 + (866 - 266) - 64 - 16 }));
  });
});

describe("cuandoEste", () => {
  it("espera a que llegue lo que se busca, y lo hace una vez", async () => {
    const algo = vi.fn();
    cuandoEste("#tarde", algo);
    await new Promise((listo) => requestAnimationFrame(listo));
    expect(algo).not.toHaveBeenCalled();
    document.body.innerHTML = '<p id="tarde"></p>';
    await vi.waitFor(() => expect(algo).toHaveBeenCalledOnce());
    document.body.append("otro cambio");
    await Promise.resolve();
    expect(algo).toHaveBeenCalledOnce();
  });
});

describe("useSaltoAlPerfil", () => {
  /** El perfil de antes, más el botón de la lista que lo abre. */
  function montarConLista(caja: { top: number; bottom: number }) {
    const montado = montar();
    montado.destino.getBoundingClientRect = () => caja as DOMRect;
    const contenedor = document.getElementById("scroll") as HTMLElement;
    contenedor.getBoundingClientRect = () => ({ top: 200, bottom: 800 }) as DOMRect;
    const boton = document.createElement("button");
    contenedor.append(boton);
    // El salto espera al siguiente fotograma; aquí, en el acto.
    vi.stubGlobal("requestAnimationFrame", (paso: FrameRequestCallback) => {
      paso(0);
      return 0;
    });
    const hook = renderHook(({ abierto }) => useSaltoAlPerfil("destino", abierto), {
      initialProps: { abierto: true },
    });
    boton.focus();
    return { ...montado, boton, hook };
  }

  it("desde la lista lleva al perfil, y al cerrarlo devuelve el foco a la fila", () => {
    const { destino, scrollTo, boton, hook } = montarConLista({ top: -500, bottom: -400 });

    hook.result.current();
    expect(scrollTo).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(destino);

    // Al cerrar, el perfil sale del DOM y se lleva el foco.
    destino.remove();
    hook.rerender({ abierto: false });
    expect(document.activeElement).toBe(boton);
  });

  it("si el perfil se cierra mientras se escribe en otro sitio, el foco se queda allí", () => {
    const { destino, hook } = montarConLista({ top: -500, bottom: -400 });
    hook.result.current();
    const buscador = document.createElement("input");
    document.body.append(buscador);
    buscador.focus();

    destino.remove();
    hook.rerender({ abierto: false });
    expect(document.activeElement).toBe(buscador);
  });

  it("desde un gráfico, con la cabecera a la vista, ni desplaza ni quita el foco", () => {
    const { scrollTo, boton, hook } = montarConLista({ top: 300, bottom: 340 });

    hook.result.current({ siNoSeVe: true });

    expect(scrollTo).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(boton);
  });

  it("desde un gráfico, con la cabecera fuera, también lleva al perfil", () => {
    const { destino, scrollTo, hook } = montarConLista({ top: 790, bottom: 830 });

    hook.result.current({ siNoSeVe: true });

    expect(scrollTo).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(destino);
  });

  it("cerrar el perfil que se abrió solo no mueve el foco", () => {
    const { boton, scrollTo, hook } = montarConLista({ top: 300, bottom: 340 });
    boton.blur();

    hook.rerender({ abierto: false });

    expect(document.activeElement).toBe(document.body);
    expect(scrollTo).not.toHaveBeenCalled();
  });
});
