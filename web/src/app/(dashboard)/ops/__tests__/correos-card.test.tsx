import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import type { Schemas } from "@/lib/api-types";
import { CorreosCard } from "../_components/observabilidad/correos-card";
import { fallo, montarOps } from "./montar-ops";

const RESUMEN: Schemas["CorreosResumen"] = {
  dias: [
    { dia: "2026-12-29", resumenes: null, avisos: null, aceptados: 6, rebotes: null, quejas: null },
    { dia: "2026-12-30", resumenes: 4, avisos: 0, aceptados: 9, rebotes: null, quejas: null },
  ],
  proveedor_informa: false,
  fallos: [{ dia: "2026-12-30", tipo: "contrasena", motivo: "network", n: 2 }],
  resumenes_en_cola: { pendientes: 3, atrasados: 1, desde: "2026-12-28T10:00:00+00:00", usuarios: 2 },
  avisos_en_cola: { pendientes: 0, atrasados: 0, organizaciones: 0 },
  generado_at: "2026-12-30T10:00:00+00:00",
};

describe("CorreosCard", () => {
  it("dice lo que espera, lo que falló y por qué", async () => {
    montarOps(<CorreosCard />, () => RESUMEN);

    expect(await screen.findByText(/^1 fuera de plazo · De 2 personas · desde el /)).toBeInTheDocument();
    expect(screen.getByText("Nada en espera")).toBeInTheDocument();
    expect(screen.getByRole("listitem")).toHaveTextContent(
      "Contraseña · No se pudo conectar con el proveedor de correo2 intentos · mié 30",
    );
    expect(screen.getByText(/^Son intentos, no correos distintos/)).toBeInTheDocument();
  });

  it("lo que espera sin ser de ninguna organización no dice «De 0 organizaciones»", async () => {
    const avisos_en_cola = { pendientes: 2, atrasados: 0, organizaciones: 0, desde: "2026-12-30T09:00:00+00:00" };
    montarOps(<CorreosCard />, () => ({ ...RESUMEN, avisos_en_cola }));

    expect(await screen.findByText(/^Desde el 30 dic 2026/)).toBeInTheDocument();
    expect(screen.queryByText(/0 organizaciones/)).not.toBeInTheDocument();
  });

  it("lo que no se midió sale «sin dato», y un cero medido sale cero", async () => {
    montarOps(<CorreosCard />, () => RESUMEN);

    const cifras = async (dia: string) =>
      within((await screen.findByRole("rowheader", { name: dia })).closest("tr")!)
        .getAllByRole("cell")
        .map((celda) => celda.textContent);
    expect(await cifras("Hoy, de momento")).toEqual(["4", "0", "9"]);
    expect(await cifras("mar 29")).toEqual(["sin dato", "sin dato", "6"]);
  });

  it("si el proveedor no informa de rebotes lo dice en vez de enseñar una columna", async () => {
    montarOps(<CorreosCard />, () => RESUMEN);

    expect(await screen.findByText(/El proveedor no informa de rebotes ni de quejas/)).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Rebotes" })).not.toBeInTheDocument();
  });

  it("con el proveedor informando, cada día trae sus rebotes y quejas", async () => {
    const [, hoy] = RESUMEN.dias;
    montarOps(<CorreosCard />, () => ({
      ...RESUMEN,
      proveedor_informa: true,
      dias: [{ ...hoy, rebotes: 1, quejas: 0 }],
      fallos: [],
    }));

    expect(await screen.findByRole("columnheader", { name: "Rebotes" })).toBeInTheDocument();
    expect(screen.queryByText(/El proveedor no informa/)).not.toBeInTheDocument();
    expect(screen.getByText("No consta ningún fallo de envío")).toBeInTheDocument();
  });

  it("si la API falla lo dice en el panel y deja reintentar", async () => {
    montarOps(<CorreosCard />, fallo);

    expect(await screen.findByText("No se pudo cargar el estado de los correos")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /reintentar/i })).toBeInTheDocument();
  });
});
