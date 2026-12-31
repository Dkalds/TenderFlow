import { beforeEach, describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import { AmbitoIntro } from "@/components/layout/ambito-intro";

beforeEach(() => window.localStorage.clear());

const franja = () => screen.queryByRole("complementary", { name: "Qué es el ámbito" });

describe("AmbitoIntro", () => {
  it("se muestra a quien no la ha cerrado, en lenguaje de usuario, y no en móvil", () => {
    render(<AmbitoIntro />);
    // No «todas las pantallas»: Oportunidades, Equipo o Mi perfil no llevan la barra.
    expect(screen.getByText("El ámbito filtra las pantallas que llevan esta barra.")).toBeInTheDocument();
    expect(franja()).toHaveTextContent(/Si compartes el enlace, compartes el ámbito\./);
    expect(franja()).not.toHaveTextContent(/dirección de la página/);
    // A 375 px empujaría la primera ficha del Radar fuera de la pantalla (`e2e/responsive.spec.ts`).
    expect(franja()).toHaveClass("hidden", "md:flex");
    // Se retira mientras los primeros pasos del Resumen explican el ámbito; el `data-slot`
    // lo fija `resumen/_components/__tests__/primeros-pasos.test.tsx`.
    expect(franja()).toHaveClass("[body:has([data-slot=ambito-en-pasos])_&]:hidden");
  });

  it("al cerrarla desaparece y no vuelve en otra visita", () => {
    const { unmount } = render(<AmbitoIntro />);
    fireEvent.click(screen.getByRole("button", { name: "Entendido, no volver a mostrar" }));
    expect(franja()).toBeNull();

    unmount();
    render(<AmbitoIntro />);
    expect(franja()).toBeNull();
  });

  it("con un localStorage roto se muestra en vez de lanzar", () => {
    window.localStorage.setItem("lsap:v1:ambito-intro-vista", "{no-json");
    render(<AmbitoIntro />);
    expect(franja()).toBeInTheDocument();
  });
});
