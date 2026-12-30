/** Buscador del maestro: orden por cabecera, paginación con recuento honesto y sus estados. */
import * as React from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { ApiError } from "@/lib/api-client";
import { conProveedores } from "@/test/proveedores";

// La estrella es `SeguirBoton`: aquí se prueba cómo lo monta la fila, con la
// empresa 3 ya vigilada, no el seguimiento.
const { alternar, vigilada } = vi.hoisted(() => {
  // Una lista siempre: con un `string`, `includes` buscaría una subcadena y «13» contaría como vigilada.
  const vigilada = (ids: string | readonly string[]) => (typeof ids === "string" ? [ids] : ids).includes("3");
  return { vigilada, alternar: vi.fn((ids: string | readonly string[]) => !vigilada(ids)) };
});
vi.mock("@/hooks/use-seguimiento", () => ({
  useSeguimiento: () => ({
    ids: new Set(["3"]),
    sigue: vigilada,
    alternar,
    seguir: vi.fn(),
    dejar: vi.fn(),
    isLoading: false,
    enVuelo: false,
  }),
}));

import { MaestroList } from "../_components/maestro-list";
import { ventanaDePaginas } from "../_components/paginador";
import type { EmpresaRow } from "../_hooks/use-maestro";

const INDRA: EmpresaRow = {
  empresa_id: 1,
  nombre_canonico: "Indra Sistemas, S.A.",
  nif_canonico: "A28599033",
  es_ute: 0,
  es_pyme: 0,
  grupo: "Indra",
  n_adjudicaciones: 148,
  importe_total: 412_000_000,
};
const ROWS: EmpresaRow[] = [
  INDRA,
  { ...INDRA, empresa_id: 2, nombre_canonico: "UTE Indra-Telefónica", nif_canonico: null, es_ute: 1, grupo: null },
  { ...INDRA, empresa_id: 3, nombre_canonico: "Seidor, S.A.", nif_canonico: "A58245757", es_pyme: 1, grupo: null },
];

function renderLista(overrides: Partial<React.ComponentProps<typeof MaestroList>> = {}) {
  const props: React.ComponentProps<typeof MaestroList> = {
    search: "",
    onSearchChange: vi.fn(),
    fromDeepLink: false,
    rows: ROWS,
    total: 1284,
    page: 0,
    onPageChange: vi.fn(),
    sortKey: "importe",
    sortDir: "desc",
    onSort: vi.fn(),
    selectedId: 1,
    onSelect: vi.fn(),
    onWatchToggled: vi.fn(),
    loading: false,
    error: null,
    onRetry: vi.fn(),
    ...overrides,
  };
  render(<MaestroList {...props} />, { wrapper: conProveedores() });
  return props;
}

describe("ventanaDePaginas", () => {
  it.each([
    ["las pinta todas cuando caben", 0, 4, [0, 1, 2, 3]],
    ["con 107 páginas enseña una ventana alrededor de la actual", 50, 107, [47, 48, 49, 50, 51, 52, 53]],
    ["no se sale por el principio", 0, 107, [0, 1, 2, 3, 4, 5, 6]],
    ["ni por el final", 106, 107, [100, 101, 102, 103, 104, 105, 106]],
  ])("%s", (_, pagina, paginas, ventana) => {
    expect(ventanaDePaginas(pagina, paginas)).toEqual(ventana);
  });
});

describe("MaestroList", () => {
  it("cuenta sobre el total del filtro, y en la primera página no se puede retroceder", () => {
    renderLista();
    expect(screen.getByText(/Mostrando 1–12 de 1.284/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Página anterior" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Página siguiente" })).toBeEnabled();
    // UTE y PYME se dicen con texto, y la columna de la estrella con lo que hace.
    for (const texto of ["UTE", "PYME", "Vigilar"]) expect(screen.getByText(texto)).toBeInTheDocument();
  });

  it("cada cabecera de dato ordena", () => {
    const props = renderLista();
    fireEvent.click(screen.getByRole("button", { name: "Ordenar por NIF" }));
    expect(props.onSort).toHaveBeenCalledWith("nif");
    fireEvent.click(screen.getByRole("button", { name: "Ordenar por Importe (orden descendente)" }));
    expect(props.onSort).toHaveBeenCalledWith("importe");
  });

  it("la cabecera activa dice su sentido en el nombre, que es lo que oye el lector", () => {
    // No es una `<table>`: no hay `aria-sort`, y la flecha es un icono oculto.
    renderLista({ sortKey: "nif", sortDir: "asc" });
    expect(screen.getByRole("button", { name: "Ordenar por NIF (orden ascendente)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ordenar por Importe" })).toBeInTheDocument();
  });

  it("la estrella es el control único: dice si ya se vigila y alterna sin abrir la ficha", () => {
    const props = renderLista();
    fireEvent.click(screen.getAllByRole("button", { name: "Vigilar empresa" })[0]);
    expect(alternar).toHaveBeenCalledWith(["1"]);
    // La pantalla recibe el estado nuevo para su aviso.
    expect(props.onWatchToggled).toHaveBeenCalledWith(true);
    expect(props.onSelect).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Dejar de vigilar" })).toHaveAttribute("aria-pressed", "true");
  });

  it("marca la búsqueda que llega por deep-link y deja limpiarla", () => {
    const props = renderLista({ search: "Indra", fromDeepLink: true });
    expect(screen.getByText("desde enlace")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Limpiar búsqueda" }));
    expect(props.onSearchChange).toHaveBeenCalledWith("");
  });

  it("sin resultados dice qué probar y por qué puede faltar una empresa", () => {
    const props = renderLista({ rows: [], total: 0, search: "nadie" });
    expect(screen.getByText("Ninguna empresa coincide con la búsqueda")).toBeInTheDocument();
    expect(screen.getByText(/aún no se han incorporado al maestro/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ver todas las empresas" }));
    expect(props.onSearchChange).toHaveBeenCalledWith("");
  });

  it("sin empresas y sin búsqueda, el vacío no culpa a la búsqueda", () => {
    renderLista({ rows: [], total: 0 });
    expect(screen.getByText("El maestro todavía no tiene empresas")).toBeInTheDocument();
    expect(screen.queryByText("Ninguna empresa coincide con la búsqueda")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver los competidores" })).toBeInTheDocument();
  });

  it("el error del maestro es del bloque: mensaje humano, el detalle técnico plegado y su reintento", () => {
    const props = renderLista({
      error: new ApiError(500, "Internal Server Error", undefined, "GET /api/v1/empresas"),
    });
    const alerta = screen.getByRole("alert");
    expect(alerta).toHaveTextContent("No se pudo cargar el maestro");
    expect(alerta).toHaveTextContent("Error del servidor. Vuelve a intentarlo en unos segundos.");
    expect(screen.getByText(/500 · GET \/api\/v1\/empresas/).closest("details")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Reintentar/ }));
    expect(props.onRetry).toHaveBeenCalled();
    expect(screen.queryByText("Indra Sistemas, S.A.")).not.toBeInTheDocument();
  });

  it("cargando enseña esqueletos y no la paginación", () => {
    renderLista({ loading: true });
    expect(screen.queryByText(/Mostrando/)).not.toBeInTheDocument();
    expect(screen.queryByText("Indra Sistemas, S.A.")).not.toBeInTheDocument();
  });
});
