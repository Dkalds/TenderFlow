import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useDebounce } from "@/hooks/use-debounce";

afterEach(() => vi.useRealTimers());

it("useDebounce da el valor inicial en el acto y, tras una ráfaga, solo el último al vencer la espera", () => {
  vi.useFakeTimers();
  const { result, rerender } = renderHook((valor: string) => useDebounce(valor, 100), { initialProps: "a" });
  expect(result.current).toBe("a");

  rerender("b");
  act(() => vi.advanceTimersByTime(60));
  rerender("c");
  act(() => vi.advanceTimersByTime(99));
  expect(result.current).toBe("a");

  act(() => vi.advanceTimersByTime(1));
  expect(result.current).toBe("c");
});
