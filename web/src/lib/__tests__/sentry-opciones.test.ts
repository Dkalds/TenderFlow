import { describe, expect, it } from "vitest";
import type { Breadcrumb, ErrorEvent } from "@sentry/nextjs";
import { limpiarEvento, limpiarMiga, sinQuery } from "@/lib/sentry-opciones";

const limpiar = (parcial: Partial<ErrorEvent>) => limpiarEvento({ type: undefined, ...parcial });

describe("sinQuery", () => {
  it.each([
    ["https://outvey.example/mercado?tecnologia=SAP&organo=Acme#fila", "https://outvey.example/mercado"],
    ["/radar#detalle", "/radar"],
    ["/oportunidades/42", "/oportunidades/42"],
    ["https://outvey.example/compartido/SECRETO?x=1", "https://outvey.example/compartido/[token]"],
    ["/api/v1/pursuits/compartido/SECRETO", "/api/v1/pursuits/compartido/[token]"],
  ])("%s queda en %s", (url, limpia) => {
    expect(sinQuery(url)).toBe(limpia);
  });
});

describe("limpiarEvento", () => {
  it("el enlace del dossier compartido no viaja en ningún campo", () => {
    const pagina = "https://outvey.example/compartido/SECRETO";
    const evento = limpiar({
      transaction: "/compartido/SECRETO",
      request: { url: pagina, headers: { Referer: pagina } },
      contexts: { nextjs: { request_path: "/compartido/SECRETO" } },
      exception: {
        // Un script incrustado en la página tiene por fichero la propia página.
        values: [{ value: `falló ${pagina}`, stacktrace: { frames: [{ filename: pagina }, { function: "f" }] } }, {}],
      },
    });
    expect(JSON.stringify(evento)).not.toContain("SECRETO");
  });

  it("la URL y el Referer viajan sin query", () => {
    const { request } = limpiar({
      request: {
        url: "https://outvey.example/mercado?empresa=Acme+SL",
        headers: { Referer: "https://outvey.example/cuentas?q=Acme", "User-Agent": "Firefox" },
      },
    });
    expect(request).toEqual({
      url: "https://outvey.example/mercado",
      headers: { Referer: "https://outvey.example/cuentas", "User-Agent": "Firefox" },
    });
  });

  it("no viajan la query aparte, las cookies ni el cuerpo", () => {
    const { request } = limpiar({
      request: {
        url: "/login",
        query_string: "redirect=/mercado",
        cookies: { session: "token" },
        data: { mensaje: "texto del formulario" },
      },
    });
    expect(request).toEqual({ url: "/login" });
  });

  it("de las cabeceras solo pasan host, user-agent y referer, se escriban como se escriban", () => {
    const { request } = limpiar({
      request: {
        headers: {
          Host: "outvey.example",
          "user-agent": "Firefox",
          cookie: "session=valor",
          Authorization: "Bearer valor",
          "x-forwarded-for": "203.0.113.7",
          "x-vercel-ip-city": "Madrid",
          "x-nonce": "abc",
          "content-security-policy": "script-src 'nonce-abc'",
        },
      },
    });
    expect(request?.headers).toEqual({ Host: "outvey.example", "user-agent": "Firefox" });
  });

  it("la ruta que apunta el SDK de Next viaja sin query", () => {
    const { contexts } = limpiar({
      contexts: { nextjs: { request_path: "/mercado?empresa=Acme", router_kind: "App Router" } },
    });
    expect(contexts?.nextjs).toEqual({ request_path: "/mercado", router_kind: "App Router" });
  });

  it("del usuario solo queda el id, y sin id, nada", () => {
    const datos = { email: "ana@acme.es", username: "ana", ip_address: "203.0.113.7" };
    expect(limpiar({ user: { id: "u_1", ...datos } }).user).toEqual({ id: "u_1" });
    expect(limpiar({ user: datos }).user).toEqual({});
  });

  it("un evento sin petición ni usuario pasa tal cual", () => {
    expect(limpiar({ message: "boom" })).toEqual({ type: undefined, message: "boom" });
  });
});

describe("limpiarMiga", () => {
  it("descarta las de consola", () => {
    expect(limpiarMiga({ category: "console", message: "objeto de dominio" })).toBeNull();
  });

  it.each<[string, Breadcrumb, Breadcrumb["data"]]>([
    [
      "navegación",
      { category: "navigation", data: { from: "/mercado?organo=Acme", to: "/radar?p=2" } },
      { from: "/mercado", to: "/radar" },
    ],
    [
      "red",
      { category: "fetch", data: { url: "/api/v1/licitaciones?q=Acme", status_code: 200 } },
      { url: "/api/v1/licitaciones", status_code: 200 },
    ],
    ["interfaz, sin datos", { category: "ui.click", message: "button.tf-boton" }, undefined],
  ])("las de %s viajan sin query", (_tipo, miga, data) => {
    expect(limpiarMiga({ ...miga })).toEqual({ ...miga, data });
  });
});
