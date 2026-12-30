/**
 * `competencia/loading.tsx` envuelve el espacio y la ficha de empresa (el
 * prefetch de un enlace a una empresa se detiene en él): tiene que mirar la ruta.
 */
import { expect, it, vi } from "vitest";
import { render } from "@testing-library/react";
import { irA } from "@/test/navegacion-superficial";
import CompetenciaLoading from "../loading";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

const PIEZAS = ["space-shell-esqueleto", "empresas-esqueleto", "ficha-empresa-esqueleto"];

it.each([
  ["/competencia", ["space-shell-esqueleto"]],
  // Empresas y Revisión van a sangre: con relleno, saltaría al llegar la columna del maestro.
  ["/competencia?vista=empresas", ["space-shell-esqueleto", "empresas-esqueleto"]],
  ["/competencia?vista=revision", ["space-shell-esqueleto", "empresas-esqueleto"]],
  ["/competencia?vista=utes", ["space-shell-esqueleto"]],
  ["/competencia/empresa/7", ["ficha-empresa-esqueleto"]],
])("el esqueleto de %s es el de su pantalla", (url, esperadas) => {
  irA(url);
  const { container } = render(<CompetenciaLoading />);
  expect(PIEZAS.filter((slot) => container.querySelector(`[data-slot="${slot}"]`))).toEqual(esperadas);
});

it("el marco del espacio lleva una pestaña por vista", () => {
  irA("/competencia");
  const { container } = render(<CompetenciaLoading />);
  expect(container.querySelectorAll('[data-slot="pestana-esqueleto"]').length).toBeGreaterThan(1);
});
