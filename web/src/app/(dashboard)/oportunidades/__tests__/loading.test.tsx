/**
 * `oportunidades/loading.tsx` envuelve la página del espacio y la ficha: mira la
 * ruta y pinta el tablero para el espacio y la ficha para cualquier hija.
 */
import { describe, expect, it, vi } from "vitest";
import { render } from "@testing-library/react";
import { irA } from "@/test/navegacion-superficial";
import OportunidadesLoading from "../loading";
import OportunidadLoading from "../[id]/loading";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

describe("loading de Oportunidades", () => {
  it.each([
    ["/oportunidades", ["space-shell-esqueleto", "tablero-esqueleto"]],
    ["/oportunidades/123", ["ficha-esqueleto"]],
  ])("en %s pinta solo %j", (ruta, esperadas) => {
    irA(ruta);
    const { container } = render(<OportunidadesLoading />);
    const piezas = ["space-shell-esqueleto", "tablero-esqueleto", "ficha-esqueleto"];
    expect(piezas.filter((slot) => container.querySelector(`[data-slot="${slot}"]`))).toEqual(esperadas);
  });

  it("la ficha es la misma desde el `loading.tsx` del espacio y desde el suyo", () => {
    irA("/oportunidades/123");
    const desdeElEspacio = render(<OportunidadesLoading />).container.innerHTML;
    expect(render(<OportunidadLoading />).container.innerHTML).toBe(desdeElEspacio);
  });
});
