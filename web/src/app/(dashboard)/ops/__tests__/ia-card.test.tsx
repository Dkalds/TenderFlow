/** Ops › Ejecuciones: el gasto de la IA contra sus topes y el botón que la apaga para todos. */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import type { Schemas } from "@/lib/api-types";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));

import { IaCard } from "../_components/ejecuciones/ia-card";
import { escrituras, fallo, montarOps } from "./montar-ops";

type EstadoIA = Schemas["EstadoIA"];

const SIN_EXAMEN = { aprobado: false, examinados: 0, medida: null, evaluado_at: null, titular_desde: null };
const IA: EstadoIA = {
  apagada: false,
  modo: "corta",
  hoy: { gastado_usd: 3.2, tope_usd: 5, pct: 64 },
  mes: { gastado_usd: 41, tope_usd: 50, pct: 82 },
  organizaciones: [{ id: 3, nombre: "Consultora Norte", gastado_usd: 2.5 }],
  usuarios: [],
  modelos: [
    {
      tarea: "etiquetado",
      modelo: "casa/titular",
      aprobado: true,
      examinados: 4,
      medida: 0.862,
      evaluado_at: "2026-12-28T10:00:00+00:00",
      titular_desde: "2026-12-20T10:00:00+00:00",
      degradado: true,
    },
    { tarea: "fichas", modelo: "casa/configurado", ...SIN_EXAMEN, degradado: false },
  ],
};

/** Monta la tarjeta; el `PUT` de la bandera cambia lo que contesta la lectura siguiente. */
function montar(estado: Partial<EstadoIA> | Response = {}) {
  let apagada: boolean | undefined;
  return montarOps(<IaCard />, (_url, metodo) => {
    if (metodo === "PUT") {
      apagada = !(estado as EstadoIA).apagada;
      return { status: "ok" };
    }
    if (estado instanceof Response) return estado;
    return { ...IA, ...estado, ...(apagada !== undefined && { apagada }) };
  });
}

const pulsar = async (name: string) => fireEvent.click(await screen.findByRole("button", { name }));

describe("IaCard", () => {
  it("dice lo gastado, el tope y la parte, y quién la usa hoy", async () => {
    montar();

    expect(await screen.findByText("3,20 US$")).toBeInTheDocument();
    expect(screen.getByText("Tope de 5,00 US$: 64 % gastado")).toBeInTheDocument();
    expect(screen.getByText("Al llegar a un tope, se corta")).toBeInTheDocument();
    expect(screen.getByText("Consultora Norte")).toBeInTheDocument();
    expect(screen.getByText("Nadie ha gastado hoy.")).toBeInTheDocument();
    expect(screen.getByText(/NVIDIA no lo factura/)).toBeInTheDocument();
  });

  it.each([
    ["corta", "Tope de 5,00 US$: 100 % gastado. Cortada hasta mañana"],
    ["avisa", "Tope de 5,00 US$: 100 % gastado. Sigue funcionando"],
  ] as const)("con el tope agotado y el modo «%s» dice qué pasa", async (modo, texto) => {
    montar({ modo, hoy: { gastado_usd: 5, tope_usd: 5, pct: 100 } });

    expect(await screen.findByText(texto)).toBeInTheDocument();
  });

  it("sin contador no enseña un cero ni dice que nadie la usa", async () => {
    const sinDato = { gastado_usd: null, tope_usd: 5, pct: null };
    montar({ hoy: sinDato, mes: { ...sinDato, tope_usd: null }, organizaciones: null, usuarios: null });

    expect(await screen.findAllByText("Sin dato")).toHaveLength(2);
    expect(screen.getAllByText("Sin dato.")).toHaveLength(2);
    expect(screen.getByText("No se pudo leer el contador de gasto. Tope de 5,00 US$.")).toBeInTheDocument();
    expect(screen.queryByText("Nadie ha gastado hoy.")).not.toBeInTheDocument();
  });

  it("dice qué sacó cada modelo, y si el examen aún no ha corrido cuál se usa", async () => {
    montar();

    expect(await screen.findByText(/^Acierta el 86,2/)).toBeInTheDocument();
    expect(screen.getByText(/Acierta bastante menos/)).toBeInTheDocument();
    expect(screen.getByText("casa/configurado")).toBeInTheDocument();
    expect(screen.getByText("Aún no ha corrido el examen de modelos: se usa el configurado.")).toBeInTheDocument();
  });

  it("apagarla pide confirmación y dice qué deja de funcionar", async () => {
    const fetchMock = montar();

    await pulsar("Apagar la IA");
    expect(screen.getByRole("alert")).toHaveTextContent(/Dejan de funcionar el asistente, los resúmenes/);
    expect(screen.getByRole("button", { name: "Cancelar" })).toHaveFocus();
    await pulsar("Cancelar");
    expect(escrituras(fetchMock)).toEqual([]);

    await pulsar("Apagar la IA");
    await pulsar("Sí, apagar");
    expect(await screen.findByText("La IA está apagada para todos")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Volver a encender" })).toBeInTheDocument();
    expect(escrituras(fetchMock)).toEqual([
      ["PUT", "/api/v1/feature-flags", { flags: [{ flag: "ia_apagada", enabled: true, rollout_pct: 100 }] }],
    ]);
  });

  it("volver a encenderla también se confirma", async () => {
    const fetchMock = montar({ apagada: true });

    await pulsar("Volver a encender");
    await pulsar("Sí, encender");
    await waitFor(() => expect(screen.queryByText("La IA está apagada para todos")).not.toBeInTheDocument());
    expect(await screen.findByRole("button", { name: "Apagar la IA" })).toBeInTheDocument();
    expect(escrituras(fetchMock)).toEqual([
      ["PUT", "/api/v1/feature-flags", { flags: [{ flag: "ia_apagada", enabled: false, rollout_pct: 100 }] }],
    ]);
  });

  it("con la lectura caída dice que falló y no ofrece un botón a ciegas", async () => {
    montar(await fallo());

    expect(await screen.findByText("No se pudo cargar el gasto de la IA")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /la IA|encender/ })).not.toBeInTheDocument();
  });

  it("si la lectura falla después de apagarla, avisa de que lo que se ve es antiguo", async () => {
    const caida = await fallo();
    let leida = false;
    montarOps(<IaCard />, (_url, metodo) => {
      if (metodo === "PUT") return { status: "ok" };
      if (leida) return caida;
      leida = true;
      return IA;
    });

    await pulsar("Apagar la IA");
    await pulsar("Sí, apagar");

    expect(await screen.findByText("No se pudo actualizar: lo que ves puede ser antiguo")).toBeInTheDocument();
    expect(screen.getByText("3,20 US$")).toBeInTheDocument();
  });
});
