import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { useDebounce } from "@/hooks/use-debounce";

describe("useDebounce", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("devuelve el valor inicial y aplica el nuevo al cumplirse el plazo, no antes", () => {
    const { result, rerender } = renderHook(({ value }) => useDebounce(value, 100), {
      initialProps: { value: "primero" },
    });
    expect(result.current).toBe("primero");

    rerender({ value: "segundo" });
    act(() => vi.advanceTimersByTime(99));
    expect(result.current).toBe("primero");

    act(() => vi.advanceTimersByTime(1));
    expect(result.current).toBe("segundo");
  });

  it("agrupa los cambios seguidos: solo llega a verse el último", () => {
    // Se guarda lo que devuelve cada render: mirando solo el final, un hook que
    // no cancelara los temporizadores también acabaría en «d».
    const vistos = new Set<string>();
    const { rerender } = renderHook(
      ({ value }) => {
        vistos.add(useDebounce(value, 100));
      },
      { initialProps: { value: "a" } },
    );

    for (const value of ["b", "c", "d"]) {
      act(() => vi.advanceTimersByTime(60));
      rerender({ value });
    }
    act(() => vi.advanceTimersByTime(99));
    expect([...vistos]).toEqual(["a"]);

    act(() => vi.advanceTimersByTime(1));
    expect([...vistos]).toEqual(["a", "d"]);
  });
});
