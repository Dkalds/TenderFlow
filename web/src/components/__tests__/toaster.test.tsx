/** El toast es la tarjeta de la app, no la demo de Sonner. */
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, act } from "@testing-library/react";
import { toast } from "sonner";

vi.mock("next-themes", () => ({ useTheme: () => ({ resolvedTheme: "light" }) }));

import { Toaster } from "@/components/toaster-sonner";

afterEach(() => {
  act(() => {
    toast.dismiss();
  });
});

describe("Toaster", () => {
  it.each([
    ["error", "lucide-circle-alert", "text-destructive"],
    ["success", "lucide-circle-check", "text-success"],
    ["warning", "lucide-triangle-alert", "text-warning"],
    ["info", "lucide-info", "text-info"],
  ] as const)("%s: icono de contorno con su color, sin la paleta de Sonner", async (tipo, ...clases) => {
    render(<Toaster />);
    act(() => {
      toast[tipo](`Aviso ${tipo}`);
    });
    const caja = (await screen.findByText(`Aviso ${tipo}`)).closest("[data-sonner-toast]");
    expect(caja).not.toBeNull();
    expect(caja).not.toHaveAttribute("data-rich-colors", "true");
    // Una utilidad de Tailwind pierde contra la hoja de Sonner (sin capa): la
    // superficie no va en `toastOptions.classNames`.
    expect(caja!.className).not.toMatch(/--normal-|shadow-|text-muted-foreground/);
    const icono = caja!.querySelector("[data-icon] svg");
    expect(icono).toHaveClass(...clases);
    expect(icono).toHaveAttribute("aria-hidden", "true");
  });

  it("la superficie la pone globals.css con los tokens", () => {
    const hoja = readFileSync(path.resolve(__dirname, "../../app/globals.css"), "utf8");
    const piel = hoja.match(/html \[data-sonner-toaster\]\[data-sonner-theme\] \{([^}]*)\}/)?.[1] ?? "";
    expect(piel).toContain("--normal-bg: hsl(var(--card))");
    expect(piel).toContain("--normal-border: hsl(var(--border))");
    expect(piel).toContain("--normal-text: hsl(var(--card-foreground))");
  });
});
