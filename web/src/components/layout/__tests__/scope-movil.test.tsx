/**
 * La barra de ámbito de móvil (`components/layout/scope-movil.tsx`) y su hoja
 * (`hoja-ambito.tsx`): la fila resume el ámbito sin esconder nada, y en la hoja
 * está todo lo que la barra de escritorio pone a la vista.
 */
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";

const ruta = vi.hoisted(() => ({ actual: "/radar" }));
vi.mock("next/navigation", () => ({ usePathname: () => ruta.actual }));
vi.mock("@/components/layout/menus-diferidos", () => ({
  VistasDiferidas: () => <button type="button">Vistas</button>,
  ExportarDiferido: ({ label }: { label: string }) => <button type="button">{label}</button>,
}));

import { describirFueraDeAmbito } from "@/components/layout/scope-barras";
import { BarraAmbitoMovil, type BarraAmbitoMovilProps } from "@/components/layout/scope-movil";

/** Monta la barra y devuelve su fila y los avisos que emite. */
function montar(extra: Partial<BarraAmbitoMovilProps> = {}) {
  const quitar = vi.fn();
  const onAbrir = vi.fn();
  const barra = () => (
    <BarraAmbitoMovil
      chips={[
        { key: "Tecnología", value: "SAP", remove: quitar },
        { key: "CCAA", value: "Madrid", remove: vi.fn() },
      ]}
      recuento="42 licitaciones"
      fueraDeAmbito={null}
      onClearOutOfScope={vi.fn()}
      historial={{ canUndo: true, canRedo: false, undo: vi.fn(), redo: vi.fn() }}
      editor={<p>editor del ámbito</p>}
      onAbrir={onAbrir}
      extraExport={{}}
      {...extra}
    />
  );
  const { rerender } = render(barra());
  const irA = (otra: string) => {
    ruta.actual = otra;
    rerender(barra());
  };
  return { fila: screen.getByRole("button", { name: /^Ámbito/ }), quitar, onAbrir, irA };
}

/** La hoja llega con `next/dynamic` al abrirse. */
async function abrirHoja(fila: HTMLElement) {
  fireEvent.click(fila);
  return within(await screen.findByRole("dialog", { name: "Ámbito" }, { timeout: 15_000 }));
}

describe("BarraAmbitoMovil", () => {
  it("se cierra al cambiar de pantalla, y al volver no se abre sola", async () => {
    const { fila, irA } = montar();
    await abrirHoja(fila);
    irA("/detalle");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    irA("/radar");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("resume en una fila los filtros, cuántos son y el recuento, y solo existe por debajo de md", () => {
    const { fila } = montar();
    expect(fila).toHaveClass("md:hidden");
    expect(fila).toHaveTextContent("Ámbito2Tecnología SAP · CCAA Madrid42 licitaciones");
  });

  it.each([
    [1, false, "Sin filtros · 1 no aplica"],
    [2, false, "Sin filtros · 2 no aplican"],
    [1, true, "Sin filtros · 1 se resalta"],
    [2, true, "Sin filtros · 1 se resalta · 1 no aplica"],
  ])("sin filtros lo dice, y avisa de los %i que no recortan (resalta la comunidad: %s)", (cuantos, resalta, texto) => {
    const fueraDeAmbito = describirFueraDeAmbito(cuantos, resalta);
    expect(montar({ chips: [], fueraDeAmbito }).fila).toHaveTextContent(texto);
  });

  it("abre una hoja con los chips, el editor, deshacer, vistas, exportar y «Ver»", { timeout: 30_000 }, async () => {
    const { fila, quitar, onAbrir } = montar();
    const hoja = await abrirHoja(fila);
    expect(onAbrir).toHaveBeenCalled();
    expect(hoja.getByText("editor del ámbito")).toBeInTheDocument();
    expect(hoja.getByRole("button", { name: "Deshacer cambio de ámbito" })).toBeEnabled();
    expect(hoja.getByRole("button", { name: "Rehacer cambio de ámbito" })).toBeDisabled();
    for (const name of ["Vistas", "Exportar"]) expect(hoja.getByRole("button", { name })).toBeInTheDocument();

    fireEvent.click(hoja.getByRole("button", { name: "Quitar tecnología SAP" }));
    expect(quitar).toHaveBeenCalled();

    fireEvent.click(hoja.getByRole("button", { name: "Ver 42 licitaciones" }));
    expect(fila).toHaveAttribute("aria-expanded", "false");
  });

  it("mientras llega el recuento, «Ver» no inventa un número", { timeout: 30_000 }, async () => {
    const hoja = await abrirHoja(montar({ recuento: "—" }).fila);
    expect(hoja.getByRole("button", { name: "Ver resultados" })).toBeInTheDocument();
  });

  it("donde no se cuenta ni se exporta, la fila y la hoja solo acotan", { timeout: 30_000 }, async () => {
    const { fila } = montar({ recuento: null, extraExport: null });
    expect(fila).toHaveTextContent(/^Ámbito2Tecnología SAP · CCAA Madrid$/);

    const hoja = await abrirHoja(fila);
    expect(hoja.getByRole("button", { name: "Vistas" })).toBeInTheDocument();
    expect(hoja.queryByRole("button", { name: /Exportar/ })).not.toBeInTheDocument();
    expect(hoja.queryByText(/licitaciones|—/)).not.toBeInTheDocument();
    fireEvent.click(hoja.getByRole("button", { name: "Ver resultados" }));
    expect(fila).toHaveAttribute("aria-expanded", "false");
  });
});
