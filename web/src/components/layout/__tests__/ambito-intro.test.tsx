/**
 * Explicación de primer uso de la barra de ámbito: aparece la primera vez, se
 * cierra con un botón con nombre y no vuelve en ese navegador.
 */
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

import { AmbitoIntro } from "@/components/layout/ambito-intro";

beforeEach(() => {
  window.localStorage.clear();
});
afterEach(() => cleanup());

const franja = () => screen.queryByRole("complementary", { name: "Qué es el ámbito" });

describe("AmbitoIntro", () => {
  it("se muestra a quien no la ha cerrado nunca", () => {
    render(<AmbitoIntro />);
    expect(franja()).toBeInTheDocument();
    expect(screen.getByText("El ámbito filtra todas las pantallas.")).toBeInTheDocument();
  });

  it("habla en lenguaje de usuario, no de cómo está hecha la barra", () => {
    render(<AmbitoIntro />);
    // Fuera «vive en la dirección de la página» y la lista de los seis
    // controles: basta con qué hace, cómo se añade y qué pasa al compartirlo.
    expect(franja()).toHaveTextContent(/Si compartes el enlace, compartes el ámbito\./);
    expect(franja()).not.toHaveTextContent(/dirección de la página/);
  });

  it("al cerrarla desaparece y se recuerda", () => {
    const { unmount } = render(<AmbitoIntro />);
    fireEvent.click(screen.getByRole("button", { name: "Entendido, no volver a mostrar" }));
    expect(franja()).toBeNull();

    // Otra visita en el mismo navegador: ya no sale.
    unmount();
    render(<AmbitoIntro />);
    expect(franja()).toBeNull();
  });

  it("no ocupa la primera pantalla en móvil: oculta por debajo de md", () => {
    // jsdom no evalúa media queries, así que se fija la clase. A 375 px la
    // franja eran ~200 px que empujaban las acciones de la primera ficha del
    // Radar fuera del viewport (`e2e/responsive.spec.ts`).
    render(<AmbitoIntro />);
    expect(franja()).toHaveClass("hidden", "md:flex");
  });

  it("se retira mientras los primeros pasos del Resumen explican el ámbito", () => {
    // Por CSS, así que se fija la clase; el `data-slot` lo fija
    // `resumen/_components/__tests__/primeros-pasos.test.tsx`.
    render(<AmbitoIntro />);
    expect(franja()).toHaveClass("[body:has([data-slot=ambito-en-pasos])_&]:hidden");
  });

  it("sobrevive a un localStorage roto sin romper la barra", () => {
    // Clave con JSON inválido: `getJSON` cae al valor por defecto y la franja
    // se muestra en vez de lanzar.
    window.localStorage.setItem("lsap:v1:ambito-intro-vista", "{no-json");
    render(<AmbitoIntro />);
    expect(franja()).toBeInTheDocument();
  });
});
