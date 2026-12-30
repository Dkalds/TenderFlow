/** F6.2 — la vista de Datos enseña cada reporte con su expediente y su comentario. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { ReportesCard } from "../_components/calidad-datos/reportes-card";
import { escrituras, fallo, montarOps } from "./montar-ops";

const reporte = (id: number, licitacion_id: string, cambios: object) => ({
  id,
  licitacion_id,
  tipo: "importe",
  creado_en: "2026-12-01T10:00:00+00:00",
  fuente: "placsp",
  titulo: "Soporte SAP",
  comentario: null,
  ...cambios,
});

const montar = (total: number, abiertos: number, items: object[]) =>
  montarOps(<ReportesCard />, () => ({ total, abiertos, items }));

afterEach(() => vi.unstubAllGlobals());

describe("ReportesCard", () => {
  it("lleva al expediente y dice qué se reportó y con qué comentario", async () => {
    montar(3, 2, [
      reporte(1, "2026/LIC/1", { comentario: "Lleva IVA" }),
      reporte(2, "X-2", { tipo: "ccaa", titulo: null }),
    ]);

    expect(await screen.findByRole("link", { name: "Soporte SAP" })).toHaveAttribute(
      "href",
      "/detalle?lic=2026%2FLIC%2F1",
    );
    expect(screen.getByText("Importe erróneo")).toBeInTheDocument();
    expect(screen.getByText("Lleva IVA")).toBeInTheDocument();
    // Sin expediente no hay enlace a una ficha que daría 404.
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(screen.getByText("Sin comentario")).toBeInTheDocument();
    // La lista está recortada y lo dice.
    expect(screen.getByText(/Se enseñan 2 de 3/)).toBeInTheDocument();
    expect(screen.getByText("2 por contrastar")).toBeInTheDocument();
  });

  it("dice en qué acabó cada uno y no reabre lo que cerró una persona", async () => {
    const resuelto_en = "2026-12-02T10:00:00+00:00";
    const fetchMock = montar(3, 0, [
      reporte(1, "A", { resuelto_en, estado: "corregido", regla: "la_fuente_dice_otra_cosa" }),
      reporte(2, "B", { resuelto_en, estado: "no_contrastable", regla: "la_fuente_no_lo_publica" }),
      reporte(3, "C", { resuelto_en, estado: "coincide_con_la_fuente", regla: null }),
    ]);

    expect(await screen.findByText(/la fuente publica otro dato y ya se ha guardado/)).toBeInTheDocument();
    expect(screen.getByText(/la fuente no publica este dato/)).toBeInTheDocument();
    expect(screen.getByText("3 recibidos")).toBeInTheDocument();
    expect(screen.getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([
      "El dato es correcto: Importe erróneo, A",
      "Ya está corregido: Importe erróneo, B",
      "El dato es correcto: Importe erróneo, B",
    ]);

    fireEvent.click(screen.getByRole("button", { name: "Ya está corregido: Importe erróneo, B" }));
    expect(escrituras(fetchMock)).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: /^Confirmar: ya está corregido/ }));
    const ruta = "/api/v1/admin/revision/reportes/2/resolver";
    await waitFor(() => expect(escrituras(fetchMock)[0]).toEqual(["POST", ruta, { aceptar: true }]));
  });

  it("sin reportes lo dice", async () => {
    montar(0, 0, []);
    expect(await screen.findByText("Nadie ha reportado nada")).toBeInTheDocument();
  });

  it("con la consulta caída no afirma que no hay reportes", async () => {
    montarOps(<ReportesCard />, fallo);
    expect(await screen.findByText("No se pudieron cargar los reportes")).toBeInTheDocument();
    expect(screen.queryByText("Nadie ha reportado nada")).not.toBeInTheDocument();
  });
});
