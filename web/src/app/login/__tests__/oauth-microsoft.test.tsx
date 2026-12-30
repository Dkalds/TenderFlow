/**
 * El botón de Microsoft con su bandera puesta. Va en su propio fichero porque
 * `MICROSOFT_HABILITADO` se resuelve al evaluar el módulo: la variable tiene que
 * estar en el entorno antes del import, y eso lo garantiza `vi.hoisted`.
 */
import { expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

vi.hoisted(() => {
  process.env.NEXT_PUBLIC_OAUTH_MICROSOFT = "1";
});
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn(), primeraVez: vi.fn() }));
vi.mock("@/lib/auth", () => ({ useSession: () => ({ user: null, isLoading: false }) }));

import LoginPage from "@/app/login/page";

it("Microsoft se ofrece, detrás de Google, cuando el despliegue lo declara", () => {
  render(<LoginPage />);

  const google = screen.getByRole("button", { name: "Continuar con Google" });
  const microsoft = screen.getByRole("button", { name: "Continuar con Microsoft" });
  expect(google.compareDocumentPosition(microsoft) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});
