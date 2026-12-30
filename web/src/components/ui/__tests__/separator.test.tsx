import { expect, it } from "vitest";
import { render } from "@testing-library/react";
import { Separator } from "@/components/ui/separator";

it("es un filete horizontal que el lector de pantalla no anuncia", () => {
  const { container } = render(<Separator />);
  expect(container.firstChild).toHaveAttribute("role", "none");
  expect(container.firstChild).toHaveClass("h-[1px]", "w-full");
});
