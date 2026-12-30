/**
 * Los `?vista=` heredados de `/mi-pipeline` aterrizan donde vive hoy cada
 * vista. El reenvío conserva el resto de la query —el ámbito— y **sustituye**
 * el `vista` viejo en vez de arrastrarlo, que es lo que un redirect de
 * `next.config.ts` con `has` no puede garantizar.
 */
import * as React from "react";
import { beforeEach, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
// Aquí solo importa qué vista se monta y a dónde se reenvía: la agenda es de cartón.
vi.mock("next/dynamic", () => ({ default: () => () => <p>agenda</p> }));
vi.mock("@/components/layout/space-shell", () => ({
  useSpaceView: () => ({ view: "agenda", setView: vi.fn() }),
  SpaceShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

import MiPipelinePage from "@/app/(dashboard)/mi-pipeline/page";
import { irA, router } from "@/test/navegacion-superficial";

function renderCon(query: string) {
  irA(`/mi-pipeline?${query}`);
  render(<MiPipelinePage />);
}

beforeEach(() => router.replace.mockClear());

it.each(["", "vista=pipeline"])("«?%s» monta la agenda y no reenvía", (query) => {
  renderCon(query);
  expect(screen.getByText("agenda")).toBeInTheDocument();
  expect(router.replace).not.toHaveBeenCalled();
});

it.each([
  ["vista=embudo", "/oportunidades", { vista: ["rendimiento"] }],
  ["vista=horizonte", "/mercado", { vista: ["renovaciones"] }],
  ["vista=renovaciones", "/mercado", { vista: ["renovaciones"] }],
  ["vista=cartera", "/oportunidades", { vista: ["cartera"] }],
  ["ccaa=MD&vista=cartera&origen=alerta", "/oportunidades", { vista: ["cartera"], ccaa: ["MD"], origen: ["alerta"] }],
])("«?%s» reenvía a %s sin montar la agenda", (query, pathname, esperada) => {
  renderCon(query);

  expect(screen.queryByText("agenda")).toBeNull();
  expect(router.replace).toHaveBeenCalledTimes(1);
  const [ruta, search] = String(router.replace.mock.calls[0][0]).split("?");
  expect(ruta).toBe(pathname);
  // `getAll`: un `vista` duplicado sería justo el fallo del redirect con `has`.
  const reenviada = new URLSearchParams(search);
  expect(Object.fromEntries([...reenviada.keys()].map((k) => [k, reenviada.getAll(k)]))).toEqual(esperada);
});
