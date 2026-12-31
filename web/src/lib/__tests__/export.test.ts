import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";

vi.mock("@vercel/analytics", () => ({ track: vi.fn() }));
vi.mock("@/lib/toast", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

import { track } from "@vercel/analytics";
import { toast } from "@/lib/toast";
import { buildExportUrl, csvBlob, csvCell, descargarBlob, neutralizarFormula, triggerDownload } from "@/lib/export";

/** Descargas entregadas (nombre y object URL) y object URLs liberados. */
let descargas: { nombre: string; href: string }[] = [];
let liberadas: string[] = [];

beforeEach(() => {
  descargas = [];
  liberadas = [];
  // jsdom no implementa la Object URL API.
  URL.createObjectURL = () => `blob:mock/${descargas.length}`;
  URL.revokeObjectURL = (url) => void liberadas.push(url);
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    descargas.push({ nombre: this.download, href: this.href });
  });
});

/**
 * El object URL se libera en el siguiente tick, no en el mismo: revocarlo antes
 * aborta la descarga. Sin esperarlo, además, caería en el test siguiente.
 */
const siguienteTick = () => new Promise((listo) => setTimeout(listo, 0));

afterEach(siguienteTick);

describe("buildExportUrl", () => {
  it.each([
    ["sin filtros, solo el formato", "csv", {}, undefined, "format=csv"],
    // La API acepta el literal `excel`; `xlsx` es la extensión y devuelve 422.
    ["el Excel se pide como `excel`", "excel", {}, undefined, "format=excel"],
    ["lleva los filtros", "csv", { q: "obras", estado: "PUB" }, undefined, "format=csv&q=obras&estado=PUB"],
    ["omite los filtros vacíos", "excel", { q: "obras", estado: "" }, undefined, "format=excel&q=obras"],
    ["añade los parámetros extra", "excel", { q: "obras" }, { scope: "all" }, "format=excel&q=obras&scope=all"],
    ["los extra ganan a un filtro", "csv", { scope: "filtered" }, { scope: "all" }, "format=csv&scope=all"],
  ] as const)("%s", (_caso, formato, filtros, extra, query) => {
    expect(buildExportUrl("/api/v1/custom/endpoint", formato, filtros, extra)).toBe(`/api/v1/custom/endpoint?${query}`);
  });
});

describe("triggerDownload", () => {
  it.each([
    ["CSV", "/api/v1/exports/download?format=csv&q=obras", "licitaciones_20260828.csv", "csv", "exports/download"],
    // Se pide como `excel` y se mide como `xlsx`.
    ["Excel", "/api/v1/exports/download?format=excel&q=SAP", "licitaciones_20260828.xlsx", "xlsx", "exports/download"],
    ["ficha en PDF", "/api/v1/pursuits/4821/ficha.pdf", "oportunidad-4821.pdf", "pdf_oportunidad", "pursuits"],
  ])("%s: pide con la cookie, usa el nombre del servidor y lo mide", async (...caso) => {
    const [, url, nombre, formato, recurso] = caso;
    const headers = { "Content-Disposition": `attachment; filename="${nombre}"` };
    const fetchMock = vi.fn(async () => new Response("x", { headers }));
    vi.stubGlobal("fetch", fetchMock);

    await triggerDownload(url);

    expect(fetchMock).toHaveBeenCalledWith(url, { credentials: "include" });
    // Con un blob el navegador no ve `Content-Disposition`: el nombre va en el ancla.
    expect(descargas).toEqual([{ nombre, href: "blob:mock/0" }]);
    expect(vi.mocked(track).mock.calls).toEqual([["export_lanzado", { formato, recurso }]]);
    expect(toast.error).not.toHaveBeenCalled();
    expect(liberadas).toEqual([]);
    await siguienteTick();
    expect(liberadas).toEqual(["blob:mock/0"]);
  });

  it.each([
    // El motivo en castellano: un «respondió 422» no dice qué hacer.
    ["422", async () => new Response("", { status: 422 }), /filtro/],
    ["401", async () => new Response("", { status: 401 }), /sesión/],
    ["fallo de red", () => Promise.reject(new TypeError("offline")), /conexión/],
  ])("%s: avisa del motivo, sin entregar ni medir nada", async (_caso, responder, motivo) => {
    vi.stubGlobal("fetch", vi.fn(responder));

    await expect(triggerDownload("/api/v1/exports/download?format=excel")).resolves.toBeUndefined();

    expect(descargas).toEqual([]);
    expect(track).not.toHaveBeenCalled();
    expect(toast.error).toHaveBeenCalledTimes(1);
    const descripcion = vi.mocked(toast.error).mock.calls[0][1]?.description;
    expect(descripcion).toMatch(motivo);
    expect(descripcion).not.toMatch(/\d/);
  });
});

describe("descargarBlob", () => {
  it.each([
    // El nombre del fichero no se manda: ahí puede ir un identificador.
    ["adjudicaciones-empresa-42.csv", "adjudicaciones-empresa", "csv"],
    ["informe.pdf", "detalle", "otro"],
  ] as const)("entrega %s y lo mide como recurso «%s» en formato %s", async (nombre, recurso, formato) => {
    descargarBlob(nombre, new Blob(["a,b\n"]), recurso);

    expect(descargas).toEqual([{ nombre, href: "blob:mock/0" }]);
    expect(vi.mocked(track).mock.calls).toEqual([["export_lanzado", { formato, recurso }]]);
    await siguienteTick();
    expect(liberadas).toEqual(["blob:mock/0"]);
  });
});

describe("csvCell / neutralizarFormula", () => {
  it.each(["=1+1", "+1", "-1", "@SUM(A1)", "\t=1", "\r=1", " =1", "\u00a0@x", "\n=1"])(
    "deja como texto lo que Excel ejecutaría: %j",
    (texto) => {
      expect(neutralizarFormula(texto)).toBe(`'${texto}`);
      expect(csvCell(texto)).toBe(`"'${texto}"`);
    },
  );

  // Los mismos casos que `tests/test_exports.py`, el CSV del servidor.
  it.each([
    ["\uff1d1+1", "'\uff1d1+1"],
    ["\uff0b1", "'\uff0b1"],
    ["\uff0d1", "'\uff0d1"],
    ["\uff20SUM(A1)", "'\uff20SUM(A1)"],
    ["\u0002=1+1", "'=1+1"],
    ["\u000b=1+1", "'\n=1+1"],
    ["Soporte\u000bSAP\u0002", "Soporte\nSAP"],
  ])("trata %j como el CSV del servidor", (texto, esperado) => {
    expect(neutralizarFormula(texto)).toBe(esperado);
  });

  it.each(["", "Obras", "Avión \u{1f6e9}", "a=b", "1,5", "x -y", "https://x.example/?a=1"])(
    "no toca el texto normal: %j",
    (texto) => {
      expect(neutralizarFormula(texto)).toBe(texto);
    },
  );

  it.each([
    ['di "hola"', '"di ""hola"""'],
    [null, '""'],
    [undefined, '""'],
    [12.5, '"12.5"'],
    // Un número negativo es un número, no una fórmula.
    [-3.5, '"-3.5"'],
  ])("csvCell(%j) es %s", (valor, celda) => {
    expect(csvCell(valor)).toBe(celda);
  });
});

it("csvBlob separa con punto y coma y lleva el BOM, como el CSV de la API", async () => {
  const filas = [
    ["a", "b"],
    ["x;y", 1],
  ];
  const bytes = new Uint8Array(await csvBlob(filas).arrayBuffer());
  expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
  expect(new TextDecoder().decode(bytes)).toBe('"a";"b"\n"x;y";"1"');
});
