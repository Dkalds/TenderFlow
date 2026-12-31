import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NUMBER_SHORTCUTS, teclaDeOtroControl, useKeyboardShortcuts } from "@/hooks/use-keyboard-shortcuts";
import { legacyRedirects, redirectsDeEspaciosAbsorbidos, SUBRUTAS_MOVIDAS } from "@/lib/space-views";
import { useUiStore } from "@/lib/ui-store";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

/** Pinta el HTML y devuelve el elemento donde está el foco: el marcado con `id=foco`. */
function pintar(html: string): HTMLElement {
  document.body.innerHTML = html;
  return document.getElementById("foco")!;
}

function pulsar(key: string, opciones: KeyboardEventInit = {}, target: EventTarget = window) {
  target.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, ...opciones }));
}

const paletaAbierta = () => useUiStore.getState().commandOpen;

beforeEach(() => useUiStore.setState({ commandOpen: false, shortcutsHelpOpen: false }));
afterEach(() => void (document.body.innerHTML = ""));

describe("NUMBER_SHORTCUTS", () => {
  it("cubren los dos espacios primarios y ninguna ruta retirada que solo sobrevive como redirect", () => {
    const destinos = NUMBER_SHORTCUTS.map((s) => s.href);
    expect(destinos).toEqual(expect.arrayContaining(["/radar", "/oportunidades"]));
    const retiradas = [...legacyRedirects(), ...redirectsDeEspaciosAbsorbidos(), ...SUBRUTAS_MOVIDAS];
    expect(retiradas.filter((r) => destinos.includes(r.source))).toEqual([]);
  });
});

describe("useKeyboardShortcuts", () => {
  it.each([
    ["Ctrl+K", { ctrlKey: true }, ""],
    ["Cmd+K", { metaKey: true }, ""],
    ["Ctrl+K escribiendo en un campo", { ctrlKey: true }, '<input id="foco">'],
  ])("%s abre la paleta", (_caso, opciones, html) => {
    renderHook(() => useKeyboardShortcuts());
    pulsar("k", opciones, pintar(html) ?? window);
    expect(paletaAbierta()).toBe(true);
  });

  it.each(NUMBER_SHORTCUTS)("«$key» lleva a $href", ({ key, href }) => {
    renderHook(() => useKeyboardShortcuts());
    pulsar(key);
    expect(push).toHaveBeenCalledWith(href);
  });

  it.each([
    ["en un campo", '<input id="foco">'],
    ["en un editor rico", '<div id="foco" contenteditable="true"></div>'],
    ["en un listbox con su propio typeahead", '<div role="listbox"><div id="foco"></div></div>'],
  ])("los números no navegan %s", (_caso, html) => {
    renderHook(() => useKeyboardShortcuts());
    const foco = pintar(html);
    // jsdom no implementa `isContentEditable` a partir del atributo.
    if (foco.hasAttribute("contenteditable")) Object.defineProperty(foco, "isContentEditable", { value: true });
    pulsar("1", {}, foco);
    expect(push).not.toHaveBeenCalled();
  });

  it("deja al navegador los números con modificador, y una tecla sin atajo no hace nada", () => {
    renderHook(() => useKeyboardShortcuts());
    pulsar("1", { altKey: true });
    pulsar("z");
    expect(push).not.toHaveBeenCalled();
  });

  it("«?» abre la ayuda de atajos", () => {
    renderHook(() => useKeyboardShortcuts());
    pulsar("?");
    expect(useUiStore.getState().shortcutsHelpOpen).toBe(true);
  });

  it("«/» lleva el foco al buscador de la pantalla", () => {
    renderHook(() => useKeyboardShortcuts());
    const buscador = pintar('<div data-search-input><input id="foco"></div>');
    pulsar("/");
    expect(buscador).toHaveFocus();
    expect(paletaAbierta()).toBe(false);
  });

  it("«/» abre la capa que guarda el buscador, no la paleta", () => {
    renderHook(() => useKeyboardShortcuts());
    const abrir = vi.fn();
    pintar('<button id="foco" data-search-opener></button>').addEventListener("click", abrir);
    pulsar("/");
    expect(abrir).toHaveBeenCalledTimes(1);
    expect(paletaAbierta()).toBe(false);
  });

  it.each([
    ["sin buscador", ""],
    ["cuyo buscador no admite foco", "<input data-search-input disabled>"],
  ])("«/» abre la paleta en una pantalla %s", (_caso, html) => {
    renderHook(() => useKeyboardShortcuts());
    pintar(html);
    pulsar("/");
    expect(paletaAbierta()).toBe(true);
  });

  it("al desmontar deja de escuchar", () => {
    renderHook(() => useKeyboardShortcuts()).unmount();
    pulsar("1");
    expect(push).not.toHaveBeenCalled();
  });
});

describe("teclaDeOtroControl", () => {
  it.each([
    ["las flechas de un select cambian su opción, no la fila", "ArrowDown", '<select id="foco"></select>', true],
    [
      "X dentro de un diálogo no descarta la fila de detrás",
      "x",
      '<div role="dialog"><button id="foco"></button></div>',
      true,
    ],
    ["las flechas desplazan una región con scroll propio", "ArrowDown", '<div id="foco" role="region"></div>', true],
    ["las demás teclas en una región son de la lista", "j", '<div id="foco" role="region"></div>', false],
    ["fuera de esos casos, la tecla es de la lista", "j", '<p id="foco"></p>', false],
  ])("%s", (_caso, key, html, deOtro) => {
    const event = new KeyboardEvent("keydown", { key });
    pintar(html).dispatchEvent(event);
    expect(teclaDeOtroControl(event)).toBe(deOtro);
  });
});
