/**
 * `cuentas/loading.tsx` envuelve la página del espacio y la ficha (el prefetch de
 * un enlace a una cuenta se detiene en él): tiene que mirar la ruta.
 */
import { expect, it, vi } from "vitest";
import { render } from "@testing-library/react";
import { irA } from "@/test/navegacion-superficial";
import CuentasLoading from "../loading";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

const PIEZAS = ["space-shell-esqueleto", "lista-cuentas-esqueleto", "ficha-cuenta-esqueleto"];

it.each([
  ["/cuentas", ["space-shell-esqueleto", "lista-cuentas-esqueleto"]],
  ["/cuentas/12", ["ficha-cuenta-esqueleto"]],
])("el esqueleto de %s es el de su pantalla", (url, esperadas) => {
  irA(url);
  const { container } = render(<CuentasLoading />);
  expect(PIEZAS.filter((slot) => container.querySelector(`[data-slot="${slot}"]`))).toEqual(esperadas);
});
