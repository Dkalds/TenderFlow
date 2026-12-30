import type { ComponentProps } from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { Switch } from "@/components/ui/switch";

function interruptor(props: ComponentProps<typeof Switch>) {
  render(<Switch aria-label="modo oscuro" {...props} />);
  return screen.getByRole("switch", { name: "modo oscuro" });
}

describe("Switch", () => {
  it("apagado por defecto, un clic lo enciende", () => {
    const onCheckedChange = vi.fn();
    const control = interruptor({ onCheckedChange, className: "propia" });
    expect(control).toHaveAttribute("data-state", "unchecked");
    expect(control).toHaveClass("propia");
    fireEvent.click(control);
    expect(onCheckedChange).toHaveBeenCalledWith(true);
  });

  it("desactivado conserva su estado y no cambia", () => {
    const onCheckedChange = vi.fn();
    const control = interruptor({ onCheckedChange, disabled: true, defaultChecked: true });
    expect(control).toBeDisabled();
    fireEvent.click(control);
    expect(onCheckedChange).not.toHaveBeenCalled();
    expect(control).toHaveAttribute("data-state", "checked");
  });
});
