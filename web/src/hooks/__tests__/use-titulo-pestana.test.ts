import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { useTituloPestana } from "@/hooks/use-titulo-pestana";

describe("useTituloPestana", () => {
  beforeEach(() => {
    document.title = "Oportunidad 8 | Outvey";
  });

  it("deja el título de la ruta hasta que hay nombre y lo recupera al salir", () => {
    const { rerender, unmount } = renderHook(({ titulo }) => useTituloPestana(titulo), {
      initialProps: { titulo: null as string | null },
    });
    expect(document.title).toBe("Oportunidad 8 | Outvey");
    rerender({ titulo: "Licencias SAP · EXP-1" });
    expect(document.title).toBe("Licencias SAP · EXP-1 | Outvey");
    unmount();
    expect(document.title).toBe("Oportunidad 8 | Outvey");
  });

  it("no pisa el título que ya puso la pantalla siguiente", () => {
    const { unmount } = renderHook(() => useTituloPestana("Licencias SAP"));
    document.title = "Radar | Outvey";
    unmount();
    expect(document.title).toBe("Radar | Outvey");
  });
});
