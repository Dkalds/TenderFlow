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
  ["/radar", false, false],
  ["/detalle", true, true],
  // El histórico no tiene campo de frases ni orden por varias columnas.
  ["/detalle?historico=1", true, false],
])("en %s", (url, conFilas, conFrases) => {
  irA(url);
  render(<KeyboardHelp />);
  expect(screen.queryByText("Bajar a la siguiente") != null).toBe(conFilas);
  for (const texto of ["Ordenar también por esa columna", ...EJEMPLOS.map((e) => `«${e}»`)])
    expect(screen.queryByText(texto) != null).toBe(conFrases);
  expect(screen.getByText("Ir a Radar")).toBeInTheDocument();
});
