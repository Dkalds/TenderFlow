/**
 * La pestaña Favoritos y la nota personal de cada uno (CU-03): lo que la fila
 * enseña y qué manda al guardar. El PUT y su optimismo están en
 * `hooks/__tests__/use-watchlist-items.test.ts`.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";

const { mutate, consulta } = vi.hoisted(() => ({
  mutate: vi.fn(),
  consulta: { data: undefined as unknown, error: null as unknown, isLoading: false, refetch: vi.fn() },
}));

vi.mock("@/hooks/use-watchlist-items", () => ({
  MAX_NOTA_FAVORITO: 2000,
  useWatchlistItems: () => consulta,
  useRemoveWatchlistItem: () => ({ mutate: vi.fn() }),
  useSetWatchlistNota: () => ({ mutate, isPending: false }),
}));
vi.mock("@/hooks/use-etiquetas", () => ({ useEtiquetasDe: () => ({ data: {} }) }));
vi.mock("@/components/etiquetas/etiquetas-objeto", () => ({ EtiquetasEditor: () => null }));
vi.mock("@/components/pliego/comparacion-bandeja", () => ({ CompararBoton: () => null }));

import { FavoritosPanel } from "../_components/favoritos-panel";

const favorito = (over: Record<string, unknown> = {}) => ({
  id: 1,
  id_externo: "EXP-1",
  created_at: "2026-09-01T00:00:00Z",
  organization_id: 3,
  visibility: "private",
  nota: null,
  titulo: "Implantación SAP",
  importe: 1000,
  estado: "PUB",
  fecha_publicacion: "2026-09-01",
  ...over,
});

/** Un favorito que se llama como su expediente y vence dentro de `dias`. */
const queVence = (titulo: string, dias: number, estado = "PUB") =>
  favorito({
    id_externo: titulo,
    titulo,
    estado,
    fecha_limite: new Date(Date.now() + dias * 86_400_000).toISOString(),
  });

function pintar(...favoritos: ReturnType<typeof favorito>[]) {
  consulta.data = favoritos;
  render(<FavoritosPanel />, { wrapper: conProveedores() });
}
const titulos = () => screen.getAllByRole("link").map((enlace) => enlace.textContent);
const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const redactar = (value: string) => fireEvent.change(screen.getByRole("textbox"), { target: { value } });

beforeEach(() => {
  mutate.mockClear();
  consulta.error = null;
});

describe("Lista de favoritos", () => {
  it("si la carga falla dice que no se pudieron cargar, no que no tienes favoritos", () => {
    consulta.data = undefined;
    consulta.error = new Error("503");
    render(<FavoritosPanel />, { wrapper: conProveedores() });

    expect(screen.getByText("No se pudieron cargar tus favoritos")).toBeInTheDocument();
    expect(screen.queryByText(/No tienes licitaciones marcadas/)).not.toBeInTheDocument();
  });

  it("lo que vence antes va delante, lo vencido al final, y el estado se lee", () => {
    pintar(queVence("Vencida", -3, "ADJ"), queVence("Lejana", 30), queVence("Cercana", 2));

    expect(titulos()).toEqual(["Cercana", "Lejana", "Vencida"]);
    expect(screen.getByText("Adjudicada")).toBeInTheDocument();
    expect(screen.getByText("Vencida hace 3 d")).toBeInTheDocument();

    pulsar("Últimos marcados");
    expect(titulos()).toEqual(["Vencida", "Lejana", "Cercana"]);
  });

  it("lo anulado con el plazo corriendo va al final y sin cuenta atrás", () => {
    pintar(queVence("Anulada en plazo", 2, "ANUL"), queVence("Lejana", 30));

    expect(titulos()).toEqual(["Lejana", "Anulada en plazo"]);
    expect(screen.queryByText("2 d para cierre")).not.toBeInTheDocument();
    expect(screen.queryByText("Sin fecha límite")).not.toBeInTheDocument();
  });
});

describe("Nota del favorito", () => {
  it("se escribe en la propia fila, con contador, y se guarda", () => {
    pintar(favorito());

    pulsar("Añadir una nota");
    const campo = screen.getByRole("textbox", { name: /Nota sobre Implantación SAP/ });
    expect(campo).toHaveFocus();
    expect(campo).toHaveAttribute("maxLength", "2000");
    redactar("Pedir aclaración del lote 2");
    expect(screen.getByText("27 / 2000")).toBeInTheDocument();
    pulsar("Guardar nota");

    expect(mutate).toHaveBeenCalledWith({ idExterno: "EXP-1", nota: "Pedir aclaración del lote 2" });
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("se lee bajo el título; cancelar no guarda nada y Escape también cierra", () => {
    pintar(favorito({ nota: "Original" }));
    expect(screen.getByText("Original")).toBeInTheDocument();

    pulsar("Editar la nota");
    redactar("Cambiada");
    pulsar("Cancelar");
    expect(screen.getByText("Original")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Editar la nota" })).toHaveFocus();

    pulsar("Editar la nota");
    // El editor vuelve a abrir con la nota vigente, no con el borrador cancelado.
    expect(screen.getByRole("textbox")).toHaveValue("Original");
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "Escape" });
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(mutate).not.toHaveBeenCalled();
  });

  it("vaciar una nota existente la borra", () => {
    pintar(favorito({ nota: "Sobra" }));

    pulsar("Editar la nota");
    redactar("");
    pulsar("Borrar nota");

    expect(mutate).toHaveBeenCalledWith({ idExterno: "EXP-1", nota: "" });
  });
});
