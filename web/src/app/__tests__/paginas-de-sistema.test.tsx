/**
 * Las pantallas de sistema: que digan qué pasó, que ofrezcan una salida que
 * exista para quien las ve, y que el fallo quede reportado.
 */
import { expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";

const { reportError } = vi.hoisted(() => ({ reportError: vi.fn() }));
vi.mock("@/lib/report-error", () => ({ reportError }));

import RootNotFound from "@/app/not-found";
import DashboardNotFound from "@/app/(dashboard)/not-found";
import DashboardError from "@/app/(dashboard)/error";
import GlobalError from "@/app/global-error";

it("el 404 raíz dice qué pasó y ofrece la portada y los índices, no la consola", () => {
  render(<RootNotFound />);

  expect(screen.getByRole("heading", { level: 1, name: "Esta página no existe" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Ir a la portada" })).toHaveAttribute("href", "/");
  expect(screen.getByRole("link", { name: "Licitaciones por comunidad autónoma" })).toHaveAttribute(
    "href",
    "/licitaciones",
  );
  // Quien llega aquí suele ir sin sesión: /resumen sería otro muro de login.
  expect(document.querySelector('a[href="/resumen"]')).toBeNull();
  // Destino del enlace de salto del layout raíz.
  expect(document.querySelector("main#main-content")).toHaveAttribute("tabindex", "-1");
});

it("el 404 de la consola es el h1 de la pantalla y ofrece volver a Resumen", () => {
  render(<DashboardNotFound />);

  expect(screen.getByRole("heading", { level: 1, name: "Esta pantalla no existe" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Ir a Resumen" })).toHaveAttribute("href", "/resumen");
});

it("el error de la consola avisa en castellano, reporta el fallo y reintenta", () => {
  const retry = vi.fn();
  const error = Object.assign(new Error("fetch failed at /api/v1/x"), { digest: "abc123" });
  render(<DashboardError error={error} retry={retry} />);

  expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent("No se ha podido cargar esta pantalla");
  expect(reportError).toHaveBeenCalledWith("DashboardError", error);

  // El código y el mensaje crudo van plegados, no en el texto que se lee de un vistazo.
  const detalle = screen.getByText("Detalle técnico").closest("details");
  expect(detalle).not.toHaveAttribute("open");
  expect(detalle).toHaveTextContent("Código: abc123");

  fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
  expect(retry).toHaveBeenCalledTimes(1);
});

it("global-error explica el fallo con su código, sin estilos en línea que bloquearía la CSP (C2.8)", () => {
  const error = Object.assign(new Error("boom"), { digest: "d1g3st" });
  const html = renderToStaticMarkup(<GlobalError error={error} retry={() => {}} />);

  expect(html).toContain("La aplicación no ha podido arrancar");
  expect(html).toContain("Vuelve a intentarlo");
  expect(html).toContain("Código: d1g3st");
  // Los colores de su hoja (`global-error.css`) los comprueba `lib/__tests__/marca.test.ts`.
  expect(html).not.toContain("<style");
  expect(html).not.toMatch(/<(body|main|h1|p|button)[^>]* style="/);
});
