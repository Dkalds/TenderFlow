import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { useSortToggle } from "@/hooks/use-sort-toggle";

describe("useSortToggle", () => {
  it("sin sentido inicial empieza descendente, y repetir la columna alterna el sentido", () => {
    const { result } = renderHook(() => useSortToggle("name"));
    expect(result.current).toMatchObject({ sortKey: "name", sortDir: "desc" });
    act(() => result.current.toggleSort("name"));
    expect(result.current).toMatchObject({ sortKey: "name", sortDir: "asc" });
    act(() => result.current.toggleSort("name"));
    expect(result.current).toMatchObject({ sortKey: "name", sortDir: "desc" });
  });

  it("respeta el sentido inicial, y otra columna entra descendente", () => {
    const { result } = renderHook(() => useSortToggle<"name" | "value">("name", "asc"));
    expect(result.current).toMatchObject({ sortKey: "name", sortDir: "asc" });
    act(() => result.current.toggleSort("value"));
    expect(result.current).toMatchObject({ sortKey: "value", sortDir: "desc" });
  });
});
