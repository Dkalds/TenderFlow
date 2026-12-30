import { act, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useDebounce } from "@/hooks/use-debounce";

it("useDebounce da el valor inicial en el acto y, tras una ráfaga, solo el último al vencer la espera", () => {
  vi.useFakeTimers();
  // Lo que devuelve cada render: mirando solo el final, un hook que no cancelara
  // los temporizadores también acabaría en «d».
  const vistos = new Set<string>();
  const { rerender } = renderHook((valor: string) => void vistos.add(useDebounce(valor, 100)), { initialProps: "a" });
  expect([...vistos]).toEqual(["a"]);

  for (const valor of ["b", "c", "d"]) {
    act(() => vi.advanceTimersByTime(60));
    rerender(valor);
  }
  act(() => vi.advanceTimersByTime(99));
  expect([...vistos]).toEqual(["a"]);

  act(() => vi.advanceTimersByTime(1));
  expect([...vistos]).toEqual(["a", "d"]);
});
