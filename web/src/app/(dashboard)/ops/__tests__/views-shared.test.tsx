/**
 * Las vistas de Ops viven en `_components/<x>-view.tsx` y las monta una sola
 * entrada. Consolidar no elimina nada: la ruta absorbida sigue llevando a su
 * vista por el redirect, y la guarda de administrador viaja con la vista.
 * Que ningún `page.tsx` importe otro lo vigila `mercado/__tests__/views-shared`.
 */
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { SessionProvider } from "@/lib/auth";
import { SPACE_VIEWS, VISTAS_FUSIONADAS, legacyRedirects } from "@/lib/space-views";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { apiResponde } from "@/test/respuesta-api";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import AdministracionView from "../_components/administracion-view";
import ClientesView from "../_components/clientes-view";
import EjecucionesView from "../_components/ejecuciones-view";
import ActiveLearningView from "../_components/active-learning-view";

import { metadata as opsMeta } from "../layout";

const OPS_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const DASHBOARD_DIR = path.resolve(OPS_DIR, "..");

const read = (...segments: string[]): string => readFileSync(path.join(OPS_DIR, ...segments), "utf8");

describe("vistas de Ops", () => {
  it("cada vista declarada del espacio tiene su fichero, y la página lo monta", () => {
    // Una vista declarada sin componente caería a la de por defecto sin decir nada.
    const vistas: Record<string, string> = {
      observabilidad: "observabilidad-view",
      clientes: "clientes-view",
      ejecuciones: "ejecuciones-view",
      calidad: "calidad-datos-view",
      etiquetado: "active-learning-view",
      administracion: "administracion-view",
    };
    expect(SPACE_VIEWS.ops.map((view) => view.key).sort()).toEqual(Object.keys(vistas).sort());
    for (const view of Object.values(vistas)) {
      expect(read("page.tsx")).toContain(`./_components/${view}`);
      expect(existsSync(path.join(OPS_DIR, "_components", `${view}.tsx`))).toBe(true);
    }
  });

  it("el espacio tiene título de documento propio (WCAG 2.2 §2.4.2)", () => {
    expect(opsMeta.title).toBe("Administración");
  });

  it("el 308 de cada ruta absorbida lleva a su ?vista=, y ninguna ruta vuelve a existir a su sombra", () => {
    const redirects = new Map(legacyRedirects().map((r) => [r.source, r.destination]));
    // Las vivas y las que se fundieron en otra: para un marcador son lo mismo.
    const conRuta = [...SPACE_VIEWS.ops, ...VISTAS_FUSIONADAS.ops].filter((view) => view.from);

    expect(conRuta.map((view) => view.from).sort()).toEqual([
      "active-learning",
      "administracion",
      "calidad-datos",
      "feature-flags",
      "observabilidad",
      "webhooks",
    ]);
    for (const { from, key } of conRuta) {
      expect(redirects.get(`/${from}`)).toBe(`/ops?vista=${key}`);
      expect(existsSync(path.join(DASHBOARD_DIR, from!)), `/${from}`).toBe(false);
    }
  });

  it("una vista fundida tiene sección donde aterrizar", () => {
    // Sin el ancla en el código, el marcador aterriza arriba de Administración.
    const fuentes = ["administracion/feature-flags-card.tsx", "webhooks-view.tsx"].map((fichero) =>
      read("_components", fichero),
    );
    for (const vista of VISTAS_FUSIONADAS.ops) {
      expect(vista.ancla, `${vista.key} no declara ancla`).toBeDefined();
      expect(
        fuentes.some((fuente) => fuente.includes(`id="${vista.ancla}"`)),
        `ningún componente pinta id="${vista.ancla}"`,
      ).toBe(true);
    }
  });

  it.each([
    // Administración lleva dentro los feature flags y la lista global de webhooks.
    ["administracion", AdministracionView, /Activa o desactiva funcionalidades/i],
    ["clientes", ClientesView, /Organizaciones/i],
    ["ejecuciones", EjecucionesView, /Pasos del cierre/i],
    ["active-learning", ActiveLearningView, /Cola de etiquetado/i],
  ])("%s no monta su cuerpo para un usuario sin permisos", async (_nombre, View, cuerpo) => {
    const fetchMock = apiResponde(200, { ...respuestaDeContrato("/api/v1/auth/me"), is_admin: false });
    render(
      <SessionProvider>
        <View />
      </SessionProvider>,
      { wrapper: conProveedores() },
    );

    expect(await screen.findByText("Acceso restringido")).toBeInTheDocument();
    expect(screen.queryByText(cuerpo)).toBeNull();
    // La guarda envuelve al componente, no a su JSX: si no, sus `useQuery` ya
    // habrían salido a la API.
    expect(new Set(fetchMock.mock.calls.map((call) => String(call[0])))).toEqual(new Set(["/api/v1/auth/me"]));
  });
});
