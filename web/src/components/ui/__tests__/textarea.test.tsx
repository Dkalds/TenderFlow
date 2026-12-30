import { it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { Textarea } from "@/components/ui/textarea";

// Mismo caso que en input.test.tsx.
it("Textarea: el tamaño de letra del llamador sustituye al de campo en todos los anchos", () => {
  const ref = { current: null as HTMLTextAreaElement | null };
  render(<Textarea ref={ref} className="text-[12.5px]" />);
  const campo = screen.getByRole("textbox");
  expect(ref.current).toBe(campo);
  expect(campo.tagName).toBe("TEXTAREA");
  expect(campo).toHaveClass("text-[12.5px]");
  expect(campo).not.toHaveClass("text-campo");
  expect(campo.className).not.toMatch(/(^|\s)md:text-/);
});
