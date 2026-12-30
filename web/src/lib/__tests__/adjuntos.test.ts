import { describe, expect, it } from "vitest";
import {
  estadoDeCita,
  extensionDe,
  extensionesAdmitidas,
  extensionesCitables,
  motivoNoCitable,
  nombreParaCabecera,
  tipoDeFichero,
  validarFichero,
  type PoliticaAdjuntos,
} from "@/lib/adjuntos";

/** Una política como la que sirve `GET /pursuits/adjuntos/politica`. */
const politica: PoliticaAdjuntos = {
  almacen_disponible: true,
  max_bytes: 25 * 1024 * 1024,
  tipos: [
    { content_type: "application/pdf", extensiones: [".pdf"] },
    { content_type: "text/csv", extensiones: [".csv"] },
    { content_type: "text/plain", extensiones: [".txt", ".md"] },
  ],
  indexado_max_documentos: 5,
  indexado_max_bytes: 5 * 1024 * 1024,
  indexado_tipos: ["application/pdf", "text/plain"],
};

describe("reglas de adjuntos leídas de la política", () => {
  it.each([
    ["Propuesta.PDF", ".pdf"],
    ["presupuesto.v2.xlsx", ".xlsx"],
    [".bashrc", ""],
    ["sin-extension", ""],
    ["acaba.", ""],
  ])("la extensión de %s es «%s»", (nombre, extension) => {
    expect(extensionDe(nombre)).toBe(extension);
  });

  it("deduce el tipo de la extensión, no del que diga el sistema operativo", () => {
    expect(tipoDeFichero("ofertas.csv", politica)).toBe("text/csv");
    expect(tipoDeFichero("notas.md", politica)).toBe("text/plain");
    expect(tipoDeFichero("instalador.exe", politica)).toBeNull();
  });

  it("lista ordenadas las extensiones admitidas y las que se pueden citar", () => {
    expect(extensionesAdmitidas(politica)).toEqual([".csv", ".md", ".pdf", ".txt"]);
    expect(extensionesCitables(politica)).toEqual([".md", ".pdf", ".txt"]);
  });

  it.each([
    ["vacio.pdf", 0, { ok: false, motivo: "El fichero está vacío." }],
    ["anexos.pdf", 30 * 1024 * 1024, { ok: false, motivo: "Ocupa 30 MB y el máximo es 25 MB." }],
    ["instalador.exe", 10, { ok: false, motivo: expect.stringContaining(".csv, .md, .pdf, .txt") }],
    ["Propuesta técnica.pdf", 2048, { ok: true, contentType: "application/pdf" }],
  ])("valida %s (%i bytes) antes de subirlo", (name, size, esperado) => {
    expect(validarFichero({ name, size }, politica)).toEqual(esperado);
  });

  it("codifica el nombre para la cabecera: una cabecera solo lleva Latin-1", () => {
    expect(nombreParaCabecera("Oferta — v2 Łódź.pdf")).toBe("Oferta%20%E2%80%94%20v2%20%C5%81%C3%B3d%C5%BA.pdf");
  });

  it("explica por qué un fichero no puede citarse, en el orden del servidor", () => {
    expect(motivoNoCitable({ content_type: "application/pdf", size_bytes: 1024 }, politica)).toBeNull();
    expect(motivoNoCitable({ content_type: "text/csv", size_bytes: 1024 }, politica)).toContain(
      "no se puede leer el texto",
    );
    expect(motivoNoCitable({ content_type: "application/pdf", size_bytes: 6 * 1024 * 1024 }, politica)).toContain(
      "el máximo es 5 MB",
    );
  });

  it("traduce el estado del servidor a lo que se enseña en la fila", () => {
    const base = { indexable: true, index_error: null };
    expect(estadoDeCita({ indexable: false, index_status: null, index_error: null })).toBeNull();
    expect(estadoDeCita({ ...base, index_status: "pending" })).toEqual({
      tono: "info",
      etiqueta: "Leyendo el documento…",
    });
    expect(estadoDeCita({ ...base, index_status: "indexed" })?.etiqueta).toBe("Se puede citar");
    expect(estadoDeCita({ ...base, index_status: "sin_texto", index_error: "El PDF no tiene texto." })).toEqual({
      tono: "warning",
      etiqueta: "Sin texto que citar",
      detalle: "El PDF no tiene texto.",
    });
    expect(estadoDeCita({ ...base, index_status: "error" })?.etiqueta).toBe("No se pudo leer");
  });
});
