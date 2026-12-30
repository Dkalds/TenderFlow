import type { ReactNode } from "react";
import { expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

/**
 * `TooltipProvider` lo monta el layout del dashboard y no la pila común de
 * `SuperficiePrivada` (así `/login` no carga Radix Tooltip). Radix lanza al
 * pintar un `<Tooltip>` sin él: todo lo que cuelga de este layout lo necesita.
 */
vi.mock("@/components/layout/superficie-privada", () => ({
  SuperficiePrivada: ({ children }: { children: ReactNode }) => <>{children}</>,
}));
vi.mock("@/components/connection-banner", () => ({ ConnectionBanner: () => null }));
vi.mock("@/components/layout/console-frame", () => ({
  ConsoleFrame: ({ children, lateral }: { children: ReactNode; lateral?: ReactNode }) => (
    <main>
      {children}
      {lateral}
    </main>
  ),
}));
vi.mock("@/components/oauth-login-telemetry", () => ({ OAuthLoginTelemetry: () => null }));
vi.mock("@/components/correo-telemetry", () => ({ CorreoTelemetry: () => null }));
vi.mock("@/components/layout/overlays-dashboard", () => ({
  OverlaysDashboard: () => <Pista texto="overlay" />,
  FichaFlotanteDiferida: () => <Pista texto="ficha" />,
}));

import DashboardLayout from "@/app/(dashboard)/layout";
import { Tooltip, TooltipTrigger } from "@/components/ui/tooltip";

function Pista({ texto }: { texto: string }) {
  return (
    <Tooltip>
      <TooltipTrigger>{texto}</TooltipTrigger>
    </Tooltip>
  );
}

it("da TooltipProvider a las pantallas, a los overlays y a la ficha anclada", () => {
  render(
    <DashboardLayout>
      <Pista texto="pantalla" />
    </DashboardLayout>,
  );

  for (const name of ["pantalla", "overlay", "ficha"]) expect(screen.getByRole("button", { name })).toBeInTheDocument();
});
