import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import type { Schemas } from "@/lib/api-types";
import { conProveedores } from "@/test/proveedores";
import { RadarSubcontratas } from "../_components/radar-subcontratas";
import type { AdjudicacionSubcontrata, RadarSubcontratasConsola } from "../_hooks/use-radar-subcontratas";

const refetch = vi.fn();

const FILA: AdjudicacionSubcontrata = {
  id_externo: "ADJ-1",
  titulo: "Servicio de mantenimiento de SAP",
  organo_contratacion: "Consejería de Hacienda",
  ccaa: "MAD",
  empresa: "Grande Consultora S.A.",
  empresa_id: 7,
  es_ute: false,
  importe: 1_200_000,
  fecha_adjudicacion: "2026-12-10",
  duracion_valor: 24,
  duracion_unidad: "MON",
  segun_anuncio: "40 %",
  segun_pliego: null,
};

function pintar(datos: Partial<Schemas["BandejaSubcontratas"]> = {}, estado: Partial<RadarSubcontratasConsola> = {}) {
  const items = datos.items ?? [];
  const consola = {
    data: {
      items,
      total: items.length,
      terminos_perfil: 2,
      identidad_conocida: true,
      importe_minimo: 300_000,
      dias: 90,
      ...datos,
    },
    isPending: false,
    error: null,
    refetch,
    ...estado,
  } as RadarSubcontratasConsola;
  render(<RadarSubcontratas consola={consola} />, { wrapper: conProveedores() });
}

beforeEach(() => refetch.mockClear());

describe("RadarSubcontratas", () => {
  it("CU-61: enseña quién ganó, cuánto, dónde, cuándo, por cuánto tiempo y qué dice de subcontratar", () => {
    pintar({ items: [FILA] });

    const fila = within(screen.getByRole("listitem"));
    expect(fila.getByRole("link", { name: "Grande Consultora S.A." })).toHaveAttribute(
      "href",
      "/competencia/empresa/7",
    );
    expect(fila.getByRole("link", { name: "Servicio de mantenimiento de SAP" })).toHaveAttribute(
      "href",
      "/detalle?lic=ADJ-1",
    );
    expect(fila.getByText(/Consejería de Hacienda/)).toBeInTheDocument();
    expect(fila.getByText("10 dic 2026")).toBeInTheDocument();
    expect(fila.getByText("24 meses")).toBeInTheDocument();
    expect(fila.getByText("Anuncio:").parentElement).toHaveTextContent("Anuncio: 40 %");
    expect(fila.queryByText("Pliego:")).not.toBeInTheDocument();
  });

  it("si nadie dice nada de subcontratar pone «No consta», y sin ficha del ganador no hay enlace", () => {
    pintar({ items: [{ ...FILA, segun_anuncio: null, empresa_id: null, es_ute: true }] });

    expect(screen.getByText("No consta")).toBeInTheDocument();
    expect(screen.getByText("UTE")).toBeInTheDocument();
    expect(screen.getAllByRole("link")).toHaveLength(1);
  });

  it("dice qué entra con los límites del servidor, y si hay más de las que se ven", () => {
    pintar({ items: [FILA, { ...FILA, id_externo: "ADJ-2" }], total: 340, importe_minimo: 500_000, dias: 60 });

    expect(screen.getByText(/más de 500\.000 € que ha ganado otra empresa en los últimos 60 días/)).toHaveTextContent(
      "Se muestran los 2 más recientes.",
    );
  });

  it("sin NIF avisa de que no puede apartar lo propio", () => {
    pintar({ items: [FILA], identidad_conocida: false });
    expect(screen.getByRole("note")).toHaveTextContent(/Sin el NIF de tu empresa/);
  });

  it("con el perfil en blanco manda a rellenarlo en vez de decir que no hay contratos", () => {
    pintar({ terminos_perfil: 0 });

    expect(screen.getByText("Tu perfil no dice qué buscas")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Mi perfil/ })).toHaveAttribute("href", "/mi-perfil");
  });

  it("distingue vacío, carga y error", () => {
    pintar();
    expect(screen.getByText("Ningún contrato grande de tu perfil en estos días")).toBeInTheDocument();

    pintar({}, { data: undefined, isPending: true } as Partial<RadarSubcontratasConsola>);
    expect(screen.getByRole("status", { name: "Cargando subcontratas" })).toBeInTheDocument();

    pintar({}, { data: undefined, error: new Error("red") } as Partial<RadarSubcontratasConsola>);
    screen.getByRole("button", { name: /Reintentar/ }).click();
    expect(refetch).toHaveBeenCalledOnce();
  });
});
