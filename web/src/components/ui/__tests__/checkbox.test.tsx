import type { ComponentProps } from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { Checkbox } from "@/components/ui/checkbox";

function casilla(props: Partial<ComponentProps<typeof Checkbox>> = {}) {
  render(<Checkbox aria-label="acepto" checked={false} {...props} />);
  return screen.getByRole("checkbox");
}

describe("Checkbox", () => {
  it.each<[string, Partial<ComponentProps<typeof Checkbox>>, unknown[][]]>([
    ["un clic la marca", {}, [[true]]],
    ["desactivada no cambia", { disabled: true }, []],
    ["onClick puede cancelar el cambio con preventDefault", { onClick: (e) => e.preventDefault() }, []],
  ])("%s", (_caso, props, llamadas) => {
    const onCheckedChange = vi.fn();
    fireEvent.click(casilla({ ...props, onCheckedChange }));
    expect(onCheckedChange.mock.calls).toEqual(llamadas);
  });

  it.each([
    [false, "unchecked"],
    [true, "checked"],
  ])("checked=%s se ve y se anuncia", (checked, estado) => {
    const control = casilla({ checked, className: "propia" });
    expect(control).toHaveAttribute("aria-checked", String(checked));
    expect(control).toHaveAttribute("data-state", estado);
    expect(control).toHaveClass("propia");
  });

  it("does not toggle on Enter (WAI-ARIA: Space toggles a checkbox)", () => {
    expect(fireEvent.keyDown(casilla(), { key: "Enter" })).toBe(false);
  });
});
