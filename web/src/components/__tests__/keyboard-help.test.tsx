/** La ayuda de `?` cuenta los atajos de la pantalla en la que se abre, y solo los que ahí hacen algo. */
import { beforeEach, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { EJEMPLOS } from "@/app/(dashboard)/detalle/_lib/en-plazo/ejemplos";
import { useUiStore } from "@/lib/ui-store";
import { irA } from "@/test/navegacion-superficial";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { KeyboardHelp } from "@/components/keyboard-help";

beforeEach(() => useUiStore.setState({ shortcutsHelpOpen: true }));

it.each([
  ["/radar", false],
  ["/detalle", true],
])("en %s", (url, enLicitaciones) => {
  irA(url);
  render(<KeyboardHelp />);
  for (const texto of ["Bajar a la siguiente", "Ordenar también por esa columna", ...EJEMPLOS.map((e) => `«${e}»`)])
    expect(screen.queryByText(texto) != null).toBe(enLicitaciones);
  expect(screen.getByText("Ir a Radar")).toBeInTheDocument();
});
