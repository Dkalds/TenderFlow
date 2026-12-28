import { describe, it, expect } from "vitest";
import { render } from "@testing-library/react";
import { Skeleton, SkeletonTable } from "@/components/ui/skeleton";

describe("Skeleton", () => {
  it("renders without crashing", () => {
    const { container } = render(<Skeleton />);
    expect(container.firstChild).toBeInTheDocument();
  });

  it("applies custom className", () => {
    const { container } = render(<Skeleton className="h-4 w-32" />);
    expect(container.firstChild).toHaveClass("h-4");
    expect(container.firstChild).toHaveClass("w-32");
  });

  it("renders as a div", () => {
    const { container } = render(<Skeleton />);
    expect(container.firstChild?.nodeName).toBe("DIV");
  });
});

describe("SkeletonTable", () => {
  it("renders the header row and 6 data rows", () => {
    const { container } = render(<SkeletonTable />);
    expect(container.querySelectorAll("[data-slot=skeleton]")).toHaveLength(7);
  });
});

describe("Skeleton — manija estable", () => {
  it("lleva data-slot=skeleton además del barrido", () => {
    const { container } = render(<Skeleton />);
    expect(container.firstChild).toHaveAttribute("data-slot", "skeleton");
    expect(container.firstChild).toHaveClass("tf-shimmer");
  });
});
