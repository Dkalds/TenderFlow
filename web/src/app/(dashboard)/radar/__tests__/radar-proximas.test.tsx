import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { RadarProximas } from "../_components/radar-proximas";
import type { RadarProxima, RadarProximasConsola } from "../_hooks/use-radar-proximas";

const PROXIMA: RadarProxima = {
  id_externo: "PRE-1",
  titulo: "Programa de actividades de Navidad",
  organo_contratacion: "Distrito de Chamberí",
  importe: 351641.8,
  estado: "PRE",
  fecha_publicacion: "2026-05-22",
  fecha_prevista: "2026-11-01",
  ccaa: "MAD",
  cpv: "92000000",
  url: null,
  tecnologia: null,
};
const SIN_FECHA: RadarProxima = { ...PROXIMA, id_externo: "PRE-2", fecha_prevista: null };

/** Sin argumentos, la bandeja vacía. */
function pintar(estado: Partial<RadarProximasConsola> = {}) {
  const consola: RadarProximasConsola = {
    items: [],
    total: estado.items?.length ?? 0,
    conFechaPrevista: 0,
    estados: ["PRE", "CPM"],
    truncadas: 0,
    isLoading: false,
    error: null,
    refetch: () => {},
    ...estado,
  };
  render(<RadarProximas consola={consola} />, { wrapper: conProveedores() });
}

describe("RadarProximas", () => {
  it("cada fila enseña la fecha prevista que publicó la fuente y lleva a su ficha", () => {
    pintar({ items: [PROXIMA], conFechaPrevista: 1 });

    expect(screen.getByText("1 nov 2026")).toBeInTheDocument();
    expect(screen.queryByText("Sin fecha")).not.toBeInTheDocument();
    expect(screen.getByRole("link")).toHaveAttribute("href", "/detalle?lic=PRE-1");
  });

  it("dice «sin fecha» en vez de caer a la de publicación", () => {
    pintar({ items: [SIN_FECHA] });

    expect(screen.getByText("Sin fecha")).toBeInTheDocument();
    expect(screen.queryByText("22 may 2026")).not.toBeInTheDocument();
  });

  it("declara la cobertura con el denominador del servidor, no con las filas servidas", () => {
    pintar({ items: [PROXIMA, SIN_FECHA], total: 47, conFechaPrevista: 3 });

    expect(screen.getByText("3 de 47")).toBeInTheDocument();
  });

  it("declara el universo que aplicó el servidor, no uno escrito a mano", () => {
    // Sin filas: el único «Anuncio previo» es el de la cabecera, no el de una fila.
    pintar({ estados: ["PRE"] });

    expect(screen.getByText("Anuncio previo")).toBeInTheDocument();
  });

  it("traduce el estado con la tabla del producto y ofrece su glosario", () => {
    pintar({ items: [{ ...PROXIMA, estado: "CPM" }] });

    expect(screen.getByText("Consulta preliminar")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Qué es Consulta preliminar/ })).toBeInTheDocument();
  });

  it("vacía, que es lo habitual, explica por qué y no pinta una proporción de cero", () => {
    pintar();

    expect(screen.getByText(/Ninguna compra anunciada por ahora/)).toBeInTheDocument();
    expect(screen.getByText(/es lo habitual, no un fallo de carga/i)).toBeInTheDocument();
    expect(screen.queryByText(/traen fecha prevista publicada/)).not.toBeInTheDocument();
  });

  it("mientras carga no afirma que no haya nada", () => {
    pintar({ total: null, conFechaPrevista: null, isLoading: true });

    expect(screen.queryByText(/Ninguna compra anunciada/)).not.toBeInTheDocument();
  });

  it("un fallo de carga se declara como alerta y se puede reintentar", () => {
    pintar({ total: null, error: new Error("backend caído") });

    expect(screen.getByRole("alert")).toHaveTextContent("backend caído");
    expect(screen.getByRole("button", { name: /Reintentar/ })).toBeInTheDocument();
  });
});
