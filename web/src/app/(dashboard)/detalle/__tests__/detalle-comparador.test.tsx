/** El comparador de Detalle rellena con la ficha de cada expediente los campos que el listado no trae. */
import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { respuesta, servir } from "@/test/respuesta-api";
import { DetalleComparador } from "../_components/detalle-comparador";
import { licitacion } from "../_lib/en-plazo/__tests__/fixtures";

const FICHA = {
  organo_contratacion: "Ayuntamiento de Getafe",
  importe: 100000,
  estado: "PUB",
  fecha_publicacion: "2026-09-01",
  fecha_limite: "2026-10-30T12:00:00+00:00",
  ccaa: "Madrid",
  cpv: "72000000",
  url: null,
  tecnologia: "SAP",
  fuente: "placsp",
  tipo_contrato: "2",
  provincia: "Madrid",
  fecha_inicio: "2027-01-01",
  fecha_fin: "2028-12-31",
  descripcion: "Soporte y evolución de la plataforma SAP.",
  lotes: [],
  adjudicatarios: [],
};
const A = { id_externo: "EXP-A", titulo: "Expediente EXP-A" };
const B = { id_externo: "EXP-B", titulo: "Expediente EXP-B" };

function montar(respuestaDeB: unknown) {
  servir((url) => {
    if (url.startsWith("/api/v1/meta/filters")) {
      return { tipo_contrato: [{ codigo: "2", etiqueta: "Servicios", descripcion: null }] };
    }
    if (url === "/api/v1/licitaciones/EXP-A") return { ...FICHA, ...A };
    if (url === "/api/v1/licitaciones/EXP-B") return respuestaDeB;
    throw new Error(`petición inesperada: ${url}`);
  });
  render(<DetalleComparador filas={[licitacion(A), licitacion(B)]} onClose={() => {}} />, {
    wrapper: conProveedores(),
  });
}

const fila = (rotulo: string) => within(screen.getByRole("rowheader", { name: rotulo }).closest("tr")!);

describe("DetalleComparador", () => {
  it("compara también lo que solo trae la ficha", async () => {
    montar({ ...FICHA, ...B, fuente: "ted", provincia: "Toledo" });

    expect(await within(await screen.findByRole("dialog")).findByText("Toledo")).toBeInTheDocument();
    expect(fila("Fuente").getByText("PLACSP")).toBeInTheDocument();
    expect(fila("Fuente").getByText("TED")).toBeInTheDocument();
    expect(fila("Tipo de contrato").getAllByText("Servicios")).toHaveLength(2);
    expect(fila("Provincia").getByText("Madrid")).toBeInTheDocument();
    expect(fila("Descripción").getAllByText("Soporte y evolución de la plataforma SAP.")).toHaveLength(2);
    expect(fila("Inicio de ejecución").getAllByText(/2027/)).toHaveLength(2);
    expect(fila("Fin de ejecución").getAllByText(/2028/)).toHaveLength(2);
    expect(screen.queryByText(/Cargando la ficha/)).not.toBeInTheDocument();
  });

  it("si una ficha falla lo dice, y esa columna se queda con lo del listado", async () => {
    montar(respuesta(500, { detail: "Error interno" }));

    expect(
      await screen.findByText("No se pudo cargar la ficha de EXP-B: sus campos de ficha salen vacíos."),
    ).toBeInTheDocument();
    expect(fila("Fuente").getByText("PLACSP")).toBeInTheDocument();
  });
});
