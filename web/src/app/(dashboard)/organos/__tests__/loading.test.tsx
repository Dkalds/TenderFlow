/**
 * `organos/loading.tsx` envuelve la página del espacio y la ficha (el prefetch de un
 * enlace a un órgano se detiene en él): tiene que mirar la ruta.
 */
import { expect, it, vi } from "vitest";
import { render } from "@testing-library/react";
import { irA } from "@/test/navegacion-superficial";
import OrganosLoading from "../loading";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

const PIEZAS = ["space-shell-esqueleto", "lista-organos-esqueleto", "ficha-organo-esqueleto"];

it.each([
  ["/organos", ["space-shell-esqueleto", "lista-organos-esqueleto"]],
  ["/organos/ficha?organo=Renfe", ["ficha-organo-esqueleto"]],
])("el esqueleto de %s es el de su pantalla", (url, esperadas) => {
  irA(url);
  const { container } = render(<OrganosLoading />);
  expect(PIEZAS.filter((slot) => container.querySelector(`[data-slot="${slot}"]`))).toEqual(esperadas);
});
