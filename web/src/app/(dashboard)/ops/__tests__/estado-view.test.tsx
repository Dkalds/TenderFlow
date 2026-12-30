/**
 * La vista Estado dice lo que la API dice, no lo que dice la red:
 * `/api/v1/health` responde 200 también cuando está degradado.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import ObservabilidadView from "../_components/observabilidad-view";
import { fallo, montarOps, pedidas } from "./montar-ops";

const ERROR_DE_NAVEGADOR = {
  fingerprint: "abc",
  origen: "window.onerror",
  ruta: "/radar",
  mensaje: "Cannot read properties of undefined",
  build: "b1",
  ocurrencias: 7,
  primera_vez: "2026-10-07T10:00:00+00:00",
  ultima_vez: "2026-10-08T10:00:00+00:00",
};

const SANO = {
  status: "ok",
  db: "ok",
  redis: "ok",
  disk: "ok",
  schema_revision: "ok (v146_lic_organo_norm_index)",
  timestamp: "2026-10-09T01:42:30+00:00",
};

const montar = (health: object = SANO, admin = false) =>
  montarOps(
    <ObservabilidadView />,
    (url) => {
      if (url.startsWith("/api/v1/security/client-errors")) return { items: [ERROR_DE_NAVEGADOR] };
      return url.startsWith("/api/v1/health") ? health : {};
    },
    admin,
  );

const componentes = async () => within(await screen.findByRole("region", { name: "Componentes" }));

afterEach(() => vi.unstubAllGlobals());

describe("Ops › Estado", () => {
  it("con todo en orden lo dice una vez, sin una celda de versión que la API nunca manda", async () => {
    montar();

    expect(await screen.findByText("En línea")).toBeInTheDocument();
    expect(screen.getByText("Todos los servicios responden")).toBeInTheDocument();
    expect(screen.queryByText("Sistema operativo")).not.toBeInTheDocument();
    expect(screen.queryByText("Versión de la API")).not.toBeInTheDocument();
  });

  it("un degraded con HTTP 200 no se pinta como en línea", async () => {
    montar({ ...SANO, status: "degraded", redis: "degraded" });

    expect(await screen.findByText("Degradada")).toBeInTheDocument();
    expect(screen.queryByText("En línea")).not.toBeInTheDocument();
    expect(screen.queryByText("Todos los servicios responden")).not.toBeInTheDocument();
    // Y dice cuál, sin tener que bajar a buscarlo.
    expect(screen.getByText("Revisa: Redis")).toBeInTheDocument();
  });

  it("el esquema atrasado sale en la cabecera y en los componentes", async () => {
    montar({ ...SANO, status: "degraded", schema_revision: "behind (v140 < v146)" });

    expect(await screen.findByText("Desalineado")).toBeInTheDocument();
    const region = await componentes();
    expect(region.getByText("Esquema de la base de datos")).toBeInTheDocument();
    expect(region.getByText("behind (v140 < v146)")).toBeInTheDocument();
  });

  it("un componente que no se mide no lleva insignia de error", async () => {
    montar({ ...SANO, redis: "unconfigured" });

    const region = await componentes();
    expect(region.getByText("Sin medir")).toBeInTheDocument();
    expect(region.queryByText("Error")).not.toBeInTheDocument();
  });

  it("enseña el commit desplegado cuando la API lo manda", async () => {
    montar({ ...SANO, commit: "aaaaaaa".repeat(5) });

    expect(await screen.findByText("aaaaaaa")).toBeInTheDocument();
  });

  it("con la API caída lo dice como caída", async () => {
    montar(fallo());

    expect(await screen.findByText("Sin conexión")).toBeInTheDocument();
  });

  it("a un administrador le enseña lo que falla en el navegador", async () => {
    const fetchMock = montar(SANO, true);

    expect(await screen.findByText("Cannot read properties of undefined")).toBeInTheDocument();
    expect(screen.getByText("/radar")).toBeInTheDocument();
    expect(pedidas(fetchMock).some((url) => url.includes("/security/client-errors"))).toBe(true);
  });

  it("sin permisos no pide los errores del navegador", async () => {
    const fetchMock = montar();

    await screen.findByText("En línea");
    expect(pedidas(fetchMock).filter((url) => /\/security\/(client-errors|csp-violations)/.test(url))).toEqual([]);
    expect(screen.queryByText("Errores en el navegador")).not.toBeInTheDocument();
  });
});
