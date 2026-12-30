import { it, expect } from "vitest";
import { render } from "@testing-library/react";
import { Skeleton } from "@/components/ui/skeleton";

it("Skeleton: la manija data-slot y el barrido, con las medidas del llamador", () => {
  const { container } = render(<Skeleton className="h-4 w-32" />);
  expect(container.firstChild).toHaveAttribute("data-slot", "skeleton");
  expect(container.firstChild).toHaveClass("tf-shimmer", "h-4", "w-32");
});
