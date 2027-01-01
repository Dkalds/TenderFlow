// @vitest-environment node -- next-themes solo escribe el nonce en el servidor (sin `window`).
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";

vi.mock("next/headers", () => ({ headers: async () => new Headers({ "x-nonce": "nonce-de-la-peticion" }) }));

import PublicoDinamicoLayout from "../layout";

it("el script del tema lleva el nonce de la petición, y la página conserva la cabecera y el pie", async () => {
  const html = renderToStaticMarkup(await PublicoDinamicoLayout({ children: <p>contenido</p> }));

  expect(html).toMatch(/<script[^>]* nonce="nonce-de-la-peticion"/);
  expect(html).toContain("contenido");
  expect(html).toContain("<header");
  expect(html).toContain("<footer");
});
