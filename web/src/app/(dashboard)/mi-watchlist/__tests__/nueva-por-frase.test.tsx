/** Una regla escrita con palabras: qué se entiende, qué se guarda y qué se dice si no se entiende. */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { cuerpos, respuesta, servir } from "@/test/respuesta-api";
import { NuevaPorFrase } from "../_components/nueva-por-frase";
import { reglaSoloPalabra } from "./regla";

const CATALOGOS = { procedimiento: [], tipo_contrato: [], provincia: [] };
const ENTENDIDA = reglaSoloPalabra({ id: 0, nombre: null, ccaa: "Cataluna" });
const PREVIA = {
  total: 34,
  media_semanal: 4,
  serie_semanal: [3, 5].map((n, i) => ({ semana: `2026-07-${6 + 7 * i}`, n })),
  umbral_semanal: 50,
  ruido_alto: false,
  regla: ENTENDIDA,
  sin_guardar: [],
  muestra: [{ id_externo: "A", titulo: "Soporte SAP", organo_contratacion: "Generalitat", importe: 1000 }],
};

function montar(contesta: (frase: string) => unknown = () => PREVIA) {
  const onEncender = vi.fn().mockResolvedValue(true);
  const onMasCriterios = vi.fn();
  const api = servir((_url, _metodo, init) => contesta(JSON.parse(String(init?.body ?? "{}")).frase), []);
  render(
    <NuevaPorFrase
      catalogos={CATALOGOS}
      onEncender={onEncender}
      onMasCriterios={onMasCriterios}
      onCancelar={() => undefined}
      enfocada
    />,
    { wrapper: conProveedores() },
  );
  return { api, onEncender, onMasCriterios };
}

const campo = () => screen.getByLabelText("Escríbelo con tus palabras");
const escribir = (value: string) => fireEvent.change(campo(), { target: { value } });

describe("NuevaPorFrase", () => {
  it("mientras se escribe enseña lo entendido, cuántas hay, a qué ritmo salen y cuáles entrarían", async () => {
    montar();
    expect(campo()).toHaveFocus();
    expect(screen.getByRole("button", { name: "Encender" })).toBeDisabled();
    escribir("sap en cataluña");

    expect(await screen.findByText("Cataluña")).toBeInTheDocument();
    expect(screen.getByText("34")).toBeInTheDocument();
    expect(screen.getByText("Unas 4 por semana")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Así entraría hoy: 34" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Soporte SAP" })).toBeInTheDocument();
  });

  it("Enter antes de que llegue la previa guarda lo último escrito, con su frecuencia", async () => {
    const { onEncender } = montar((frase) => ({ ...PREVIA, regla: { ...ENTENDIDA, keyword: frase } }));
    escribir("oracle");
    fireEvent.click(screen.getByRole("button", { name: "Semanal" }));
    fireEvent.submit(campo().closest("form")!);
    await waitFor(() => expect(onEncender).toHaveBeenCalledTimes(1));
    expect(onEncender.mock.calls[0][0]).toMatchObject({
      keyword: "oracle",
      ccaa: "Cataluna",
      frequency: "weekly",
      active: true,
    });
    expect(onEncender.mock.calls[0][1]).toBe("no");
  });

  it("Enter antes de ver que algo no se guarda lo enseña primero; al repetirlo, enciende", async () => {
    const { onEncender } = montar(() => ({ ...PREVIA, ruido_alto: true, sin_guardar: ["solo pymes"] }));
    escribir("sap solo pymes");
    fireEvent.submit(campo().closest("form")!);
    expect(await screen.findByText("De la frase no se guarda: solo pymes.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Encender" })).toBeEnabled());
    expect(onEncender).not.toHaveBeenCalled();
    fireEvent.submit(campo().closest("form")!);
    await waitFor(() => expect(onEncender).toHaveBeenCalledTimes(1));
    expect(onEncender.mock.calls[0][1]).toBe("si");
  });

  it("un ejemplo se escribe solo", async () => {
    const { api } = montar();
    fireEvent.click(screen.getByRole("button", { name: "Microsoft en Andalucía" }));
    expect(campo()).toHaveValue("Microsoft en Andalucía");
    await waitFor(() => expect(cuerpos(api, "POST")).toEqual([{ frase: "Microsoft en Andalucía" }]));
  });

  it.each([
    ["si no se entiende nada", () => ({ ...PREVIA, regla: null, muestra: [] }), /No hemos entendido qué vigilar/],
    [
      "si se contradice, con lo que dice la API",
      () => respuesta(422, { detail: "El importe mínimo es mayor que el máximo." }),
      /El importe mínimo es mayor/,
    ],
    ["si la API falla, sin culpar a la frase", () => respuesta(500, {}), /No se pudo leer la frase/],
  ])("%s lo dice y no deja encender", async (_caso, contesta, mensaje) => {
    montar(contesta);
    escribir("lo que sea");
    expect(await screen.findByText(mensaje)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Encender" })).toBeDisabled();
  });

  it("avisa de lo que una regla no puede guardar y de que saldrían demasiadas", async () => {
    montar(() => ({ ...PREVIA, ruido_alto: true, sin_guardar: ["solo pymes"] }));
    escribir("sap");
    expect(await screen.findByText("De la frase no se guarda: solo pymes.")).toBeInTheDocument();
    expect(screen.getByText(/Son muchas: acótala\./)).toBeInTheDocument();
  });

  it("al formulario por campos se va con lo entendido; con una lista no se ofrece, que la perdería", async () => {
    const { onMasCriterios } = montar((frase) =>
      frase === "sap" ? PREVIA : { ...PREVIA, regla: { ...ENTENDIDA, ccaa: null, ccaas: ["Cataluna", "Madrid"] } },
    );
    escribir("sap");
    await screen.findByText("Cataluña");
    fireEvent.click(screen.getByRole("button", { name: /^Rellenar por campos/ }));
    expect(JSON.parse(onMasCriterios.mock.calls[0][0])).toEqual({ q: "SAP", ccaa: "Cataluna" });

    escribir("sap en cataluña o madrid");
    expect(await screen.findByText("Cataluña o Madrid")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Rellenar por campos/ })).toBeNull();
  });
});
