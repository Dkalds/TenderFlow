/**
 * El esqueleto de ruta de un espacio (`space-shell-esqueleto.tsx`): el relevo
 * con `SpaceShell` solo es invisible si miden lo mismo. Sin navegador se fijan
 * las clases de altura y relleno y una pestaña por vista del conmutador.
 */
import { describe, expect, it, vi } from "vitest";
import { render } from "@testing-library/react";
import { SPACE_VIEWS } from "@/lib/space-views";
import { SpaceShell } from "@/components/layout/space-shell";
import { SpaceShellEsqueleto, VistaEsqueleto } from "@/components/layout/space-shell-esqueleto";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

function montar(spaceKey: string, bleed?: boolean) {
  const { container } = render(
    <SpaceShellEsqueleto spaceKey={spaceKey} bleed={bleed}>
      <VistaEsqueleto />
    </SpaceShellEsqueleto>,
  );
  const raiz = container.querySelector('[data-slot="space-shell-esqueleto"]')!;
  return {
    raiz,
    cabecera: raiz.firstElementChild!,
    cuerpo: raiz.lastElementChild!,
    pestanas: raiz.querySelectorAll('[data-slot="pestana-esqueleto"]'),
  };
}

describe("SpaceShellEsqueleto", () => {
  it.each([
    ["mercado", SPACE_VIEWS.mercado.length],
    ["resumen", 0],
  ])("en %s promete %i pestañas, las de la tabla del conmutador", (spaceKey, pestanas) => {
    expect(montar(spaceKey).pestanas).toHaveLength(pestanas);
  });

  it("mide lo mismo que `SpaceShell`: alto total, cabecera y relleno del cuerpo", () => {
    const { container: shell } = render(
      <SpaceShell spaceKey="mercado" view="tiempo">
        <p>contenido</p>
      </SpaceShell>,
    );
    const { raiz, cabecera, cuerpo } = montar("mercado");

    for (const caja of [raiz, shell.firstElementChild]) expect(caja).toHaveClass("h-full", "min-h-0");
    for (const caja of [cabecera, shell.querySelector("header")]) expect(caja).toHaveClass("h-11", "px-4");
    for (const caja of [cuerpo, shell.querySelector('[data-slot="space-shell-cuerpo"]')]) {
      expect(caja).toHaveClass("px-4", "pt-4", "pb-6");
    }
    expect(cabecera).not.toHaveClass("border-b");
  });

  it("con `bleed`, borde duro y cuerpo sin relleno, igual que el shell", () => {
    const { cabecera, cuerpo } = montar("oportunidades", true);
    expect(cabecera).toHaveClass("border-b");
    expect(cuerpo).not.toHaveClass("px-4");
  });
});
