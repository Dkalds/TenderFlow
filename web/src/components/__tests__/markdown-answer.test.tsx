import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { MarkdownAnswer, clasificarEnlace, linkifyExpedientes } from "@/components/markdown-answer";

describe("linkifyExpedientes", () => {
  it("rewrites the turn's expedientes as markdown links", () => {
    expect(linkifyExpedientes("Ver ABC-123-XYZ-001 hoy", ["ABC-123-XYZ-001"])).toBe(
      "Ver [ABC-123-XYZ-001](/detalle?lic=ABC-123-XYZ-001) hoy",
    );
  });

  it.each([
    ["un enlace que ya lo era", "Ya enlazado: [ABC-123-XYZ](/detalle?lic=ABC-123-XYZ)", ["ABC-123-XYZ"]],
    ["el código en línea", "Código: `ABC-123-XYZ`", ["ABC-123-XYZ"]],
    ["fechas ni otro expediente", "El 2026-05-14; se parece a OTRO-2025-031.", ["ABC-123-XYZ"]],
    ["nada sin expedientes en el turno", "El 2026-05-14; se parece a OTRO-2025-031.", []],
    ["un trozo de otro más largo", "EXP-1/2025", ["EXP-1"]],
  ])("no toca %s", (_caso, texto, expedientes) => {
    expect(linkifyExpedientes(texto, expedientes)).toBe(texto);
  });

  it("si un expediente es el principio de otro, manda el más largo", () => {
    expect(linkifyExpedientes("EXP-1/2025, EXP-1 y EXP-12", ["EXP-1", "EXP-1/2025"])).toBe(
      "[EXP-1/2025](/detalle?lic=EXP-1%2F2025), [EXP-1](/detalle?lic=EXP-1) y EXP-12",
    );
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

describe("MarkdownAnswer", () => {
  it("enlaza el expediente a su ficha, en la misma pestaña", () => {
    render(<MarkdownAnswer text="La licitación ABC-123-XYZ-001 fue adjudicada." expedientes={["ABC-123-XYZ-001"]} />);
    const link = screen.getByRole("link", { name: "ABC-123-XYZ-001" });
    expect(link).toHaveAttribute("href", "/detalle?lic=ABC-123-XYZ-001");
    expect(link).not.toHaveAttribute("target");
  });

  it.each(["placsp:L01280796:2025/031", "placsp:Q2818014I:SER 12/25 (lote_1*)", "bdns:A|B:[7]"])(
    "enlaza entero %s, aunque traiga signos de Markdown o de URL",
    (id) => {
      const { container } = render(<MarkdownAnswer text={`Según [${id}], cierra el 2026-05-14.`} expedientes={[id]} />);
      const link = screen.getByRole("link");
      expect(link).toHaveAccessibleName(id);
      expect(new URL(link.getAttribute("href")!, "https://x.example").searchParams.get("lic")).toBe(id);
      expect(container).toHaveTextContent(`Según [${id}], cierra el 2026-05-14.`);
    },
  );

  it("renders markdown headings and tables", () => {
    const md = ["## Qué se licita", "", "| Expediente | Órgano |", "| --- | --- |", "| EXP-1-A | AEAT |"].join("\n");
    render(<MarkdownAnswer text={md} />);
    expect(screen.getByText("Qué se licita")).toBeInTheDocument();
    expect(screen.getByRole("table")).toHaveTextContent("AEAT");
  });

  it("de los externos enseña el dominio, los marca como no fiables y avisa de que abren fuera", () => {
    render(<MarkdownAnswer text="[ver oferta](https://dominio-atacante.example/p)" />);
    const link = screen.getByRole("link", {
      name: "ver oferta (dominio-atacante.example)(se abre en otra pestaña)",
    });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer nofollow");
  });

  it.each([
    ["un texto que es otra dirección", "[https://boe.es/a](https://otro.example/a)", "(otro.example)"],
    ["un usuario delante del dominio", "<https://boe.es@otro.example/a>", "(otro.example)"],
    ["letras de otro alfabeto", "[boe](https://bоe.es/a)", "(xn--be-fmc.es)"],
    ["un correo", "[Órgano de contratación](mailto:alguien@otro.example?subject=x)", "(alguien@otro.example)"],
  ])("el destino real se ve aunque el enlace traiga %s", (_caso, text, destino) => {
    render(<MarkdownAnswer text={text} />);
    expect(screen.getByRole("link")).toHaveTextContent(destino);
  });

  it.each(["https://boe.es/a?b=1", "alguien@boe.es"])("no repite el destino de %s, que ya se lee entero", (text) => {
    render(<MarkdownAnswer text={text} />);
    expect(screen.getByRole("link")).not.toHaveTextContent("boe.es)");
  });

  it("no pinta como enlace un esquema peligroso, solo el texto, ni imágenes remotas", () => {
    const { container } = render(
      <MarkdownAnswer text="[pulsa aquí](javascript:alert(1)) y [otro](//evil.example) ![baliza](https://t.example/p.gif)" />,
    );
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("pulsa aquí")).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  });
});
