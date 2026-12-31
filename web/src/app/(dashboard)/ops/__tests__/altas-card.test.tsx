import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import type { Schemas } from "@/lib/api-types";
import { AltasCard } from "../_components/observabilidad/altas-card";
import { fallo, montarOps } from "./montar-ops";

const DIAS = ["2026-12-21", "2026-12-22", "2026-12-23"];

const RESUMEN: Schemas["AltasResumen"] = {
  dias: DIAS,
  generado_at: "2026-12-23T10:00:00+00:00",
  fuentes: [
    {
      fuente: "placsp",
      nombre: "PLACSP",
      estado: "activa",
      con_volumen: true,
      dias: [
        { dia: DIAS[0], altas: 0, normal: 4, en_curso: false, por_debajo: true },
        { dia: DIAS[1], altas: 0, normal: 13, en_curso: false, por_debajo: true },
        { dia: DIAS[2], altas: 2, normal: 25.5, en_curso: true, por_debajo: false },
      ],
    },
    { fuente: "ted", nombre: "TED", estado: "apagada", con_volumen: true, dias: [] },
    { fuente: "bopv", nombre: "BOPV", estado: "sin_registro", con_volumen: false, dias: [] },
  ],
};

const fila = async (nombre: RegExp) => within((await screen.findByRole("rowheader", { name: nombre })).closest("tr")!);

describe("AltasCard", () => {
  it("escribe qué días están por debajo, y no solo los colorea", async () => {
    montarOps(<AltasCard />, () => RESUMEN);

    const placsp = await fila(/PLACSP/);
    expect(placsp.getByText("2 días por debajo de lo normal")).toBeInTheDocument();
    // Lo último primero, y hoy sin marca: aún no ha terminado.
    const [hoy, ayer] = placsp.getAllByRole("cell");
    expect(hoy).toHaveTextContent(/^2\s*normal 25,5$/);
    expect(ayer).toHaveTextContent(/^0\s*por debajo\s*normal 13$/);
    expect(screen.getAllByRole("columnheader").map((th) => th.textContent)).toEqual([
      "Fuente",
      "Hoy, de momento",
      "mar 22",
      "lun 21",
    ]);
  });

  it("un día que sigue a cero cuando lo normal también es cero no dice «por debajo»", async () => {
    const [placsp, ...otras] = RESUMEN.fuentes;
    const dias = placsp.dias.map((dia) => (dia.dia === DIAS[1] ? { ...dia, normal: 0 } : dia));
    montarOps(<AltasCard />, () => ({ ...RESUMEN, fuentes: [{ ...placsp, dias }, ...otras] }));

    const fuente = await fila(/PLACSP/);
    expect(fuente.getByText("1 día por debajo de lo normal · 1 día sigue a cero")).toBeInTheDocument();
    expect(fuente.getAllByRole("cell")[1]).toHaveTextContent(/^0\s*sigue a cero\s*normal 0$/);
    expect(screen.getByText(/también se señala, aunque lo normal sea cero/)).toBeInTheDocument();
  });

  it("una fuente apagada o sin estrenar no sale a cero", async () => {
    montarOps(<AltasCard />, () => RESUMEN);

    expect((await fila(/TED/)).getByRole("cell")).toHaveTextContent("Apagada: no se consulta");
    expect((await fila(/BOPV/)).getByRole("cell")).toHaveTextContent("Aún no ha corrido");
  });

  it("si la API falla lo dice en el panel y deja reintentar", async () => {
    montarOps(<AltasCard />, fallo);

    expect(await screen.findByText("No se pudieron cargar las licitaciones nuevas")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /reintentar/i })).toBeInTheDocument();
  });
});
