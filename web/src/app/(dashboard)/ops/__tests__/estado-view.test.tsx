/**
 * La vista Hoy dice lo que la API dice, no lo que dice la red:
 * `/api/v1/health` responde 200 también cuando está degradado.
 */
import { describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import ObservabilidadView from "../_components/observabilidad-view";
import { colgada, fallo, montarOps, pedidas } from "./montar-ops";

const ERROR_DE_NAVEGADOR = {
  fingerprint: "abc",
  origen: "window.onerror",
  ruta: "/radar",
  mensaje: "Cannot read properties of undefined",
  build: "2338461507",
  ocurrencias: 7,
  primera_vez: "2026-10-07T10:00:00+00:00",
  ultima_vez: "2026-10-08T10:00:00+00:00",
};
const ERROR_DE_API = {
  ...ERROR_DE_NAVEGADOR,
  fingerprint: "def",
  origen: "api",
  ruta: "GET /api/v1/licitaciones/{id}",
  mensaje: "KeyError",
  build: "a1b2c3d",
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
      if (url.startsWith("/api/v1/security/client-errors")) {
        return { items: [url.includes("origen=api") ? ERROR_DE_API : ERROR_DE_NAVEGADOR] };
      }
      if (url.startsWith("/api/v1/admin/avisos")) return { chequeo: null, enviados: [], ventana_dias: 7 };
      if (url.startsWith("/api/v1/admin/base-datos")) return fallo();
      if (url.startsWith("/api/v1/admin/solicitudes-acceso")) return [];
      // Lo que pintan lo prueban sus propios tests.
      if (/\/admin\/(altas|correos)/.test(url)) return colgada();
      return url.startsWith("/api/v1/health") ? health : {};
    },
    admin,
  );

const componentes = async () => within(await screen.findByRole("region", { name: "Componentes" }));

describe("Ops › Hoy", () => {
  it("con todo en orden lo dice una vez", async () => {
    montar();

    expect(await screen.findByText("En línea")).toBeInTheDocument();
    expect(screen.getByText("Todos los servicios responden")).toBeInTheDocument();
    expect(screen.queryByText("Sistema operativo")).not.toBeInTheDocument();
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

    expect(await screen.findByText("Revisa: Esquema de la base de datos")).toBeInTheDocument();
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

  it("lo primero son los avisos, y la base va al final", async () => {
    montar(SANO, true);

    expect(await screen.findByText("El chequeo aún no ha corrido")).toBeInTheDocument();
    const titulos = screen.getAllByRole("heading", { level: 2 }).map((titulo) => titulo.textContent);
    expect(titulos.slice(0, 3)).toEqual(["Hoy", "Avisos", "Te espera a ti"]);
    expect(titulos.at(-1)).toBe("Base de datos");
  });

  it("a un administrador le enseña las licitaciones nuevas y los correos antes que los errores", async () => {
    montar(SANO, true);

    await screen.findByRole("heading", { name: "Licitaciones nuevas" });
    const titulos = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    const desde = titulos.indexOf("Licitaciones nuevas");
    expect(titulos.slice(desde, desde + 3)).toEqual(["Licitaciones nuevas", "Correos", "Errores"]);
  });

  it("separa los de la API de los del navegador, y solo a los primeros les pone versión", async () => {
    montar(SANO, true);

    const deLaApi = within(await screen.findByRole("table", { name: "Fallos de la API, agrupados" }));
    expect(deLaApi.getByText("KeyError")).toBeInTheDocument();
    expect(deLaApi.getByText("GET /api/v1/licitaciones/{id}")).toBeInTheDocument();
    expect(deLaApi.getByText(/versión/)).toHaveTextContent("versión a1b2c3d");

    const delNavegador = within(await screen.findByRole("table", { name: "Errores del navegador, agrupados" }));
    expect(delNavegador.getByText(/referencia/)).toHaveTextContent("2338461507");
    expect(delNavegador.queryByText(/versión/)).not.toBeInTheDocument();
  });

  it("sin permisos no pide nada de administrador", async () => {
    const fetchMock = montar();

    await screen.findByText("En línea");
    expect(pedidas(fetchMock).filter((url) => /\/(admin|security)\//.test(url))).toEqual([]);
    expect(screen.queryByRole("heading", { name: "Errores" })).not.toBeInTheDocument();
    expect(screen.queryByText("Avisos")).not.toBeInTheDocument();
  });
});
