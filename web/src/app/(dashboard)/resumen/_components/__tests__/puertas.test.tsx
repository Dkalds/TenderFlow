/** Una puerta que falla sin nada que enseñar lo prueba `resumen-view.test.tsx`. */
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { conAmbito } from "@/test/con-ambito";
import { irA } from "@/test/navegacion-superficial";
import { Puertas } from "../puertas";

const RADAR = { destino: "Radar", href: "/radar", numero: "2+", texto: "calientes por revisar" };

it("una puerta ya leída conserva su cifra aunque falle al refrescarse", () => {
  irA("/resumen");
  render(
    <Puertas
      puertas={[{ destino: "Radar", href: "/radar", puerta: RADAR, falla: true }]}
      esperar={false}
      onReintentar={vi.fn()}
    />,
    { wrapper: conAmbito("") },
  );
  expect(screen.getByRole("link", { name: "2+ calientes por revisar Radar" })).toHaveAttribute("href", "/radar");
  expect(screen.queryByRole("button")).toBeNull();
});

it("las cuatro conservan tu ámbito, también la que falla y la que aún carga", () => {
  irA("/resumen?tecnologia=SAP");
  const agenda = { destino: "Agenda", href: "/mi-pipeline?filtro=go_no_go", numero: "2", texto: "decisiones" };
  render(
    <Puertas
      puertas={[
        { destino: "Agenda", href: "/mi-pipeline", puerta: agenda, falla: false },
        { destino: "Radar", href: "/radar", puerta: RADAR, falla: false },
        { destino: "Oportunidades", href: "/oportunidades", puerta: null, falla: true },
        { destino: "Licitaciones", href: "/detalle", puerta: null, falla: false },
      ]}
      esperar={false}
      onReintentar={vi.fn()}
    />,
    { wrapper: conAmbito("?tecnologia=SAP") },
  );
  expect(screen.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual([
    "/mi-pipeline?tecnologia=SAP&filtro=go_no_go",
    "/radar?tecnologia=SAP",
    "/oportunidades?tecnologia=SAP",
    "/detalle?tecnologia=SAP",
  ]);
});
