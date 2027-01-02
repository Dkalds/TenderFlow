/** `public/sw.js` (CU-62): qué enseña cada aviso push y a dónde lleva pulsarlo. */
import { readFileSync } from "node:fs";
import { beforeEach, describe, expect, it, vi } from "vitest";

const AQUI = "https://outvey.example";
const CODIGO = readFileSync("public/sw.js", "utf8");

const showNotification = vi.fn(async () => undefined);
const openWindow = vi.fn(async () => undefined);
const focus = vi.fn(async () => undefined);
let ventanas: string[];
let oyentes: Record<string, (evento: unknown) => void>;

async function lanzar(tipo: string, evento: object) {
  let espera: unknown;
  oyentes[tipo]({ ...evento, waitUntil: (promesa: unknown) => (espera = promesa) });
  await espera;
}

/** Los datos llegan como los da el navegador: `json()` lanza si no lo son. */
const llega = (texto: string | null) =>
  lanzar("push", { data: texto === null ? null : { json: () => JSON.parse(texto) as unknown } });
const pulsar = (ruta: unknown) => lanzar("notificationclick", { notification: { data: ruta, close: vi.fn() } });

beforeEach(() => {
  ventanas = [];
  oyentes = {};
  const self = {
    location: { origin: AQUI },
    registration: { showNotification },
    clients: { matchAll: async () => ventanas.map((url) => ({ url, focus })), openWindow },
    addEventListener: (tipo: string, oyente: (evento: unknown) => void) => (oyentes[tipo] = oyente),
  };
  new Function("self", CODIGO)(self);
});

describe("al llegar", () => {
  it("enseña el título y el texto, y guarda a dónde lleva", async () => {
    await llega(JSON.stringify({ titulo: "Te han mencionado", cuerpo: "Ábrelo para verlo", ruta: "/resumen" }));
    expect(showNotification).toHaveBeenCalledWith(
      "Te han mencionado",
      expect.objectContaining({ body: "Ábrelo para verlo", data: "/resumen" }),
    );
  });

  it.each([null, "no es json", "null", "{}"])("si no se entiende (%s), enseña uno genérico", async (texto) => {
    await llega(texto);
    expect(showNotification).toHaveBeenCalledWith("Tienes avisos nuevos", expect.anything());
  });
});

describe("al pulsarlo", () => {
  it("abre su pantalla", async () => {
    await pulsar("/oportunidades/7?tab=conversacion&org=3");
    expect(openWindow).toHaveBeenCalledWith(`${AQUI}/oportunidades/7?tab=conversacion&org=3`);
  });

  it.each(["https://malo.example/x", "//malo.example", "\\\\malo.example", "javascript:alert(1)", undefined])(
    "nunca sale de Outvey: %s",
    async (ruta) => {
      await pulsar(ruta);
      expect(openWindow).toHaveBeenCalledWith(`${AQUI}/resumen`);
    },
  );

  it("si ya está abierta, va a ella en vez de abrir otra", async () => {
    ventanas = [`${AQUI}/radar`, `${AQUI}/resumen`];
    await pulsar("/resumen");
    expect(focus).toHaveBeenCalledOnce();
    expect(openWindow).not.toHaveBeenCalled();
  });
});

it("no intercepta la red ni guarda nada", () => {
  expect(Object.keys(oyentes).sort()).toEqual(["notificationclick", "push"]);
});
