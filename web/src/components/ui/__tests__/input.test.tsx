import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { Input } from "@/components/ui/input";

/**
 * El tamaño que trae el llamador vale en todos los anchos. jsdom no aplica la
 * hoja, así que se mira lo que la decide: qué tamaños quedan en la lista final
 * de clases (con `text-base md:text-sm`, el `md:` sobrevivía al del llamador).
 */
describe("Input — tamaño de letra", () => {
  it.each([
    ["sin tamaño propio usa el de campo", "", ["text-campo"]],
    ["el del llamador es el único que queda", "h-7 pl-8 text-tf-meta", ["text-tf-meta"]],
    ["también si es de Tailwind", "h-7 pl-8 text-xs", ["text-xs"]],
    ["o arbitrario", "h-7 pl-8 text-[12px]", ["text-[12px]"]],
    ["uno solo desde md conserva el de campo por debajo", "md:text-xs", ["text-campo", "md:text-xs"]],
    ["un color no se lleva el tamaño", "text-muted-foreground", ["text-campo", "text-muted-foreground"]],
  ])("%s", (_caso, className, esperadas) => {
    render(<Input className={className} />);
    // Las del propio campo, no las del placeholder ni las del botón de fichero.
    const deTexto = [...screen.getByRole("textbox").classList].filter(
      (c) => /^([\w-]+:)*text-/.test(c) && !/^(placeholder|file):/.test(c),
    );
    expect(deTexto).toEqual(esperadas);
  });

  it("el tamaño de campo es de 16 px fuera de md y de 14 desde md", () => {
    // Los 16 px no son estética: iOS amplía la página al enfocar un campo más pequeño.
    const css = readFileSync(
      path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../app/globals.css"),
      "utf8",
    );
    expect(css).toMatch(/@theme\s*\{\s*--text-campo:\s*var\(--text-base\);/);
    expect(css).toMatch(/@variant md\s*\{\s*--text-campo:\s*var\(--text-sm\);/);
  });
});
