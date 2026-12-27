import { describe, expect, it } from "vitest";
import { documentosQueCasan, type DocumentoBiblioteca } from "@/lib/biblioteca";

function documento(titulo: string, extra: Partial<DocumentoBiblioteca> = {}): DocumentoBiblioteca {
  return {
    id: 1,
    organization_id: 7,
    tipo: "certificado",
    titulo,
    estado: "vigente",
    filename: "f.pdf",
    content_type: "application/pdf",
    size_bytes: 10,
    sha256: "a".repeat(64),
    created_at: "2026-10-01T10:00:00Z",
    ...extra,
  };
}

const casa = (pedido: string, titulo: string, tipo: DocumentoBiblioteca["tipo"] = "certificado") =>
  documentosQueCasan(pedido, [documento(titulo, { tipo })]).length === 1;

describe("documentosQueCasan", () => {
  it.each([
    ["Certificado UNE-EN ISO/IEC 27001:2022 en vigor", "ISO 27001"],
    ["Certificado de estar al corriente con la Seguridad Social", "Certificado Seguridad Social"],
    ["Conformidad con el Esquema Nacional de Seguridad", "ENS"],
    ["Inscripción en el ROLECE o registro equivalente", "Certificado ROLECE 2026"],
    ["Declaración responsable", "declaracion  responsable"],
    ["Póliza de responsabilidad civil", "Póliza responsabilidad civil"],
  ])("«%s» casa con «%s»", (pedido, titulo) => {
    expect(casa(pedido, titulo)).toBe(true);
  });

  it.each([
    // Otra norma de la misma familia no acredita lo mismo.
    ["Certificado ISO 27001", "ISO 9001"],
    // Una palabra suelta en común no basta.
    ["Certificado de estar al corriente con la Seguridad Social", "Plan de seguridad"],
    ["Conformidad con el Esquema Nacional de Seguridad", "Certificado Seguridad Social"],
    // Solo palabras genéricas: ni idea de cuál es.
    ["Memoria técnica", "Memoria del sistema de gestión"],
    ["Certificado", "Certificado AEAT"],
    // El año no nombra el documento.
    ["Cuentas anuales 2025", "Balance 2025"],
  ])("«%s» no casa con «%s»", (pedido, titulo) => {
    expect(casa(pedido, titulo)).toBe(false);
  });

  it("un currículum solo responde a quien pide currículos, y al revés", () => {
    expect(casa("Currículum del jefe de proyecto", "CV jefe de proyecto", "curriculum")).toBe(true);
    expect(casa("Certificado de jefe de proyecto", "Jefe de proyecto", "curriculum")).toBe(false);
    expect(casa("CV del jefe de proyecto", "Certificado jefe de proyecto", "certificado")).toBe(false);
  });

  it("deja los caducados al final y ofrece tres como mucho", () => {
    const lista = [
      documento("ISO 27001 vieja", { id: 1, estado: "caducado" }),
      documento("ISO 27001", { id: 2 }),
      documento("ISO 27001 Madrid", { id: 3 }),
      documento("ISO 27001 Barcelona", { id: 4 }),
    ];
    expect(documentosQueCasan("Certificado ISO 27001", lista).map((d) => d.id)).toEqual([2, 3, 4]);
    expect(documentosQueCasan("Certificado ISO 27001", lista.slice(0, 2)).map((d) => d.id)).toEqual([2, 1]);
  });
});
