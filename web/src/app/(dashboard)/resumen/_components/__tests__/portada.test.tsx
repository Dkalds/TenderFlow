/** Qué dice el titular lo prueba `titular.test.ts`, y cómo se ve en cada situación, `resumen-view.test.tsx`. */
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { conAmbito } from "@/test/con-ambito";
import { irA } from "@/test/navegacion-superficial";
import { Portada } from "../portada";

it("el botón del titular conserva tu ámbito", () => {
  irA("/resumen?tecnologia=SAP");
  const boton = { texto: "Verla en el Radar", href: "/radar?fila=EXP-3" };
  render(
    <Portada
      titular={{ lineas: ["Hoy cierran 4.", "Nada tuyo."], texto: "", boton, seleccion: null }}
      fallo={false}
      onAccion={vi.fn()}
    />,
    { wrapper: conAmbito("?tecnologia=SAP") },
  );
  expect(screen.getByRole("link", { name: "Verla en el Radar" })).toHaveAttribute(
    "href",
    "/radar?tecnologia=SAP&fila=EXP-3",
  );
});
