/**
 * Tests for src/components/markdown-answer.tsx — Markdown renderer +
 * linkifier de IDs de expediente.
 */

import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { MarkdownAnswer, clasificarEnlace, linkifyExpedientes } from "@/components/markdown-answer";

describe("linkifyExpedientes", () => {
  it("rewrites the turn's expedientes as markdown links", () => {
    expect(linkifyExpedientes("Ver ABC-123-XYZ-001 hoy", ["ABC-123-XYZ-001"])).toBe(
      "Ver [ABC-123-XYZ-001](/detalle?lic=ABC-123-XYZ-001) hoy",
    );
  });

  it("leaves existing markdown links untouched (no double-linking)", () => {
    const text = "Ya enlazado: [ABC-123-XYZ](/detalle?lic=ABC-123-XYZ)";
    expect(linkifyExpedientes(text, ["ABC-123-XYZ"])).toBe(text);
  });

  it("leaves inline code untouched", () => {
    const text = "Código: `ABC-123-XYZ`";
    expect(linkifyExpedientes(text, ["ABC-123-XYZ"])).toBe(text);
  });

  it("ni las fechas ni un expediente que no es del turno se enlazan", () => {
    const text = "Publicado el 2026-05-14; se parece a OTRO-2025-031.";
    expect(linkifyExpedientes(text, ["ABC-123-XYZ"])).toBe(text);
    expect(linkifyExpedientes(text, [])).toBe(text);
  });

  it("si un expediente es el principio de otro, manda el más largo", () => {
    const enlazado = linkifyExpedientes("EXP-1/2025, EXP-1 y EXP-12", ["EXP-1", "EXP-1/2025"]);
    expect(enlazado).toBe(
      "[EXP-1/2025](/detalle?lic=EXP-1%2F2025), [EXP-1](/detalle?lic=EXP-1) y EXP-12",
    );
    // Sin el largo entre los del turno, no se enlaza un trozo suyo a otra ficha.
    expect(linkifyExpedientes("EXP-1/2025", ["EXP-1"])).toBe("EXP-1/2025");
  });
});

describe("MarkdownAnswer", () => {
  it("renders expediente ids as links to /detalle", () => {
    render(
      <MarkdownAnswer text="La licitación ABC-123-XYZ-001 fue adjudicada." expedientes={["ABC-123-XYZ-001"]} />,
    );
    const link = screen.getByRole("link", { name: "ABC-123-XYZ-001" });
    expect(link).toHaveAttribute("href", "/detalle?lic=ABC-123-XYZ-001");
  });

  it.each(["placsp:L01280796:2025/031", "placsp:Q2818014I:SER 12/25 (lote_1*)", "bdns:A|B:[7]"])(
    "enlaza entero %s, aunque traiga signos de Markdown o de URL",
    (id) => {
      const { container } = render(
        <MarkdownAnswer text={`Según [${id}], cierra el 2026-05-14.`} expedientes={[id]} />,
      );
      const link = screen.getByRole("link", { name: id });
      expect(new URL(link.getAttribute("href")!, "https://x.example").searchParams.get("lic")).toBe(id);
      expect(screen.getAllByRole("link")).toHaveLength(1);
      expect(container).toHaveTextContent(`Según [${id}], cierra el 2026-05-14.`);
    },
  );

  it("renders markdown headings and tables", () => {
    const md = ["## Qué se licita", "", "| Expediente | Órgano |", "| --- | --- |", "| EXP-1-A | AEAT |"].join("\n");
    render(<MarkdownAnswer text={md} />);

    expect(screen.getByText("Qué se licita")).toBeInTheDocument();
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("AEAT")).toBeInTheDocument();
  });

  it("renders plain paragraphs", () => {
    render(<MarkdownAnswer text="Respuesta simple." />);
    expect(screen.getByText("Respuesta simple.")).toBeInTheDocument();
  });
});

describe("clasificarEnlace", () => {
  it.each([
    ["/detalle?lic=ABC-1-X", "interno"],
    ["#seccion", "interno"],
    ["https://www.contrataciondelestado.es/x", "externo"],
    ["http://example.org", "externo"],
    ["mailto:hola@example.org", "correo"],
  ])("deja pasar %s como %s", (href, tipo) => {
    expect(clasificarEnlace(href)).toBe(tipo);
  });

  it.each([
    "javascript:alert(1)",
    "JaVaScRiPt:alert(1)",
    "java" + String.fromCharCode(10) + "script:alert(1)",
    "data:text/html;base64,PHNjcmlwdD4=",
    "vbscript:x",
    "file:///etc/passwd",
    "//evil.example/login",
    // `\` y tabulador: el navegador los reinterpreta y "/…/evil" acaba siendo "//evil".
    "/" + String.fromCharCode(92) + "evil.example",
    "/" + String.fromCharCode(9) + "/evil.example",
    "evil.example/login",
    "ftp://evil.example",
    "",
    undefined,
  ])("descarta %j", (href) => {
    expect(clasificarEnlace(href)).toBeNull();
  });
});

describe("MarkdownAnswer: enlaces del modelo", () => {
  it("marca los externos como no fiables y los abre fuera", () => {
    render(<MarkdownAnswer text="[ver oferta](https://dominio-atacante.example/p)" />);
    const link = screen.getByRole("link", { name: "ver oferta" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer nofollow");
  });

  it("no pinta como enlace un esquema peligroso: queda solo el texto", () => {
    render(<MarkdownAnswer text="[pulsa aquí](javascript:alert(1)) y [otro](//evil.example)" />);
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("pulsa aquí")).toBeInTheDocument();
  });

  it("no pinta imágenes remotas", () => {
    const { container } = render(<MarkdownAnswer text="![baliza](https://t.example/p.gif)" />);
    expect(container.querySelector("img")).toBeNull();
  });

  it("los enlaces internos a un expediente siguen en la misma pestaña", () => {
    render(<MarkdownAnswer text="Ver ABC-123-XYZ-001" expedientes={["ABC-123-XYZ-001"]} />);
    const link = screen.getByRole("link", { name: "ABC-123-XYZ-001" });
    expect(link).not.toHaveAttribute("target");
  });
});
