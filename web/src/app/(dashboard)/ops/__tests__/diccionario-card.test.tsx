/**
 * Diccionario de tecnologías: una palabra demasiado común mete miles de
 * expedientes ajenos en el radar de todos, así que nada se guarda sin haber
 * enseñado antes cuántos traería.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() } }));

import { DiccionarioCard } from "../_components/active-learning/diccionario-card";
import { escrituras, montarOps, pedidas } from "./montar-ops";

const termino = (keyword: string, tecnologia = "SAP") => ({
  tecnologia,
  keyword,
  activa: true,
  origen: "semilla",
  updated_at: null,
});

const TABLA = {
  version: "v1",
  fuente: "tabla",
  tecnologias: 2,
  keywords: 3,
  items: [termino("s/4hana"), termino("abap"), termino("dynamics", "Microsoft")],
};
const SERIE = { ...TABLA, fuente: "semilla", items: [] as object[] };

const montar = (diccionario: object = TABLA) =>
  montarOps(<DiccionarioCard />, (url, metodo) => {
    if (url.includes("/feedback/taxonomia")) {
      return { etiquetas: ["SAP", "Microsoft"].map((codigo) => ({ codigo, etiqueta: codigo, tipo: "fabricante" })) };
    }
    if (url.includes("/impacto")) return { keyword: "fiori", dias: 90, expedientes_nuevos: 42000 };
    if (url.includes("/sembrar")) return { status: "ok" };
    return metodo === "PUT" ? { ...TABLA, items: [...TABLA.items, termino("fiori")] } : diccionario;
  });

const pulsar = (nombre: string) => fireEvent.click(screen.getByRole("button", { name: nombre }));
async function medir(palabra: string) {
  const campo = await screen.findByLabelText("Palabra nueva");
  fireEvent.change(campo, { target: { value: palabra } });
  pulsar("Ver impacto");
  return campo;
}

afterEach(() => vi.unstubAllGlobals());

describe("DiccionarioCard", () => {
  it("enseña las palabras de la tecnología elegida, y solo esas", async () => {
    montar();

    expect(await screen.findByRole("button", { name: "Retirar abap" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retirar dynamics" })).not.toBeInTheDocument();
  });

  it("no guarda una palabra sin enseñar antes su impacto", async () => {
    const fetchMock = montar();
    await medir(" fiori ");

    expect(
      await screen.findByText(
        /«fiori» aparece en 42\.000 expedientes guardados sin tecnología, de los últimos 90 días/,
      ),
    ).toBeInTheDocument();
    // La cifra no es el total de lo que entraría, y el aviso no lo calla.
    expect(screen.getByText(/Faltan los que hoy se descartan al entrar/)).toBeInTheDocument();
    expect(escrituras(fetchMock)).toEqual([]);

    pulsar("Añadir a SAP");
    expect(await screen.findByRole("button", { name: "Retirar fiori" })).toBeInTheDocument();
    expect(escrituras(fetchMock)[0][2]).toEqual({ tecnologia: "SAP", keyword: "fiori" });
  });

  it("cambiar la palabra tira el impacto medido, que era de otra", async () => {
    montar();
    const campo = await medir("fiori");
    await screen.findByRole("button", { name: "Añadir a SAP" });
    fireEvent.change(campo, { target: { value: "gestión" } });

    await waitFor(() => expect(screen.queryByRole("button", { name: "Añadir a SAP" })).not.toBeInTheDocument());
  });

  it("una palabra repetida se dice en el campo y no se mide", async () => {
    const fetchMock = montar();
    await medir("ABAP");

    expect(await screen.findByText("Ya está en SAP.")).toBeInTheDocument();
    expect(pedidas(fetchMock).some((url) => url.includes("/impacto"))).toBe(false);
  });

  it.each([
    ["codifica la palabra", TABLA, "Retirar s/4hana", "tecnologia=SAP&keyword=s%2F4hana"],
    [
      "con la lista de serie, solo lo que se añadió solo",
      { ...SERIE, items: [{ ...termino("zetadesk", "Microsoft"), origen: "auto" }] },
      "Retirar zetadesk (Microsoft)",
      "tecnologia=Microsoft&keyword=zetadesk",
    ],
  ])("retirar pide confirmación: %s", async (_caso, diccionario, boton, consulta) => {
    const fetchMock = montar(diccionario);

    fireEvent.click(await screen.findByRole("button", { name: boton }));
    expect(escrituras(fetchMock)).toEqual([]);
    pulsar("Sí, retirar");

    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    const [[metodo, url]] = escrituras(fetchMock);
    expect(metodo).toBe("DELETE");
    expect(url).toContain(consulta);
  });

  it("con la lista de serie no deja editar: ofrece la copia", async () => {
    const fetchMock = montar(SERIE);

    const copiar = await screen.findByRole("button", { name: "Crear copia editable" });
    expect(screen.queryByLabelText("Palabra nueva")).not.toBeInTheDocument();
    fireEvent.click(copiar);

    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    expect(escrituras(fetchMock)[0][1]).toBe("/api/v1/tecnologias/keywords/sembrar");
  });
});
