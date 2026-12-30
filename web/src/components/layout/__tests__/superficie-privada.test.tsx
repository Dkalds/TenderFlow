import * as React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

const { cabeceras, nonces } = vi.hoisted(() => ({
  cabeceras: { actual: new Headers() },
  nonces: [] as Array<string | undefined>,
}));
vi.mock("next/headers", () => ({ headers: async () => cabeceras.actual }));
vi.mock("@/components/providers", () => ({
  Providers: ({ children, nonce }: { children: React.ReactNode; nonce?: string }) => {
    nonces.push(nonce);
    return <div data-testid="providers">{children}</div>;
  },
}));
vi.mock("@/components/toaster", () => ({ Toaster: () => <span>toaster</span> }));
vi.mock("@/components/live-region", () => ({ LiveRegion: () => <span>region-viva</span> }));

import { SuperficiePrivada } from "@/components/layout/superficie-privada";

const montar = async (peticion: HeadersInit = { "x-nonce": "n0nce" }) => {
  cabeceras.actual = new Headers(peticion);
  return render(await SuperficiePrivada({ children: <p>contenido</p> }));
};

afterEach(() => vi.unstubAllEnvs());

describe("SuperficiePrivada", () => {
  // Un `toast()` en `/login` se perdía cuando el `Toaster` solo estaba en el dashboard.
  it("monta providers con el nonce de la CSP, Toaster y región viva alrededor del contenido", async () => {
    await montar();

    const providers = screen.getByTestId("providers");
    for (const texto of ["contenido", "toaster", "region-viva"]) {
      expect(providers).toContainElement(screen.getByText(texto));
    }
    expect(nonces.at(-1)).toBe("n0nce");
  });

  it("sin nonce en la request los providers reciben undefined, no una cadena vacía", async () => {
    await montar({});
    expect(nonces.at(-1)).toBeUndefined();
  });

  it("el cargador del modo live de impeccable, con el nonce, se monta en desarrollo y nunca fuera", async () => {
    vi.stubEnv("NODE_ENV", "development");
    const script = (await montar()).container.querySelector("script");
    expect(script?.getAttribute("nonce")).toBe("n0nce");
    expect(script?.innerHTML).toContain("localhost:8400/live.js");

    vi.stubEnv("NODE_ENV", "production");
    expect((await montar()).container.querySelector("script")).toBeNull();
  });
});
