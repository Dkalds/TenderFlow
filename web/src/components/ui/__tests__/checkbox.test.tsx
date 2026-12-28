import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { Checkbox } from "@/components/ui/checkbox";

describe("Checkbox", () => {
  it("fires onCheckedChange when clicked", () => {
    const handler = vi.fn();
    render(<Checkbox aria-label="acepto" checked={false} onCheckedChange={handler} />);
    fireEvent.click(screen.getByRole("checkbox"));
    expect(handler).toHaveBeenCalledWith(true);
  });

  it("does not fire onCheckedChange when disabled", () => {
    const handler = vi.fn();
    render(<Checkbox aria-label="acepto" checked={false} disabled onCheckedChange={handler} />);
    fireEvent.click(screen.getByRole("checkbox"));
    expect(handler).not.toHaveBeenCalled();
  });

  it("follows the checked prop and exposes aria-checked", () => {
    const { rerender } = render(<Checkbox aria-label="acepto" checked={false} />);
    expect(screen.getByRole("checkbox")).toHaveAttribute("aria-checked", "false");
    expect(screen.getByRole("checkbox")).toHaveAttribute("data-state", "unchecked");
    rerender(<Checkbox aria-label="acepto" checked />);
    expect(screen.getByRole("checkbox")).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("checkbox")).toHaveAttribute("data-state", "checked");
  });

  it("does not toggle on Enter (WAI-ARIA: Space toggles a checkbox)", () => {
    render(<Checkbox aria-label="acepto" checked={false} />);
    const casilla = screen.getByRole("checkbox");
    expect(fireEvent.keyDown(casilla, { key: "Enter" })).toBe(false);
  });

  it("lets onClick cancel the toggle with preventDefault", () => {
    const handler = vi.fn();
    render(
      <Checkbox aria-label="acepto" checked={false} onClick={(e) => e.preventDefault()} onCheckedChange={handler} />,
    );
    fireEvent.click(screen.getByRole("checkbox"));
    expect(handler).not.toHaveBeenCalled();
  });

  it("applies a custom className", () => {
    render(<Checkbox aria-label="acepto" checked className="my-checkbox" />);
    expect(screen.getByRole("checkbox")).toHaveClass("my-checkbox");
  });
});
