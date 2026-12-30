/** `use-follows` y el control `SeguirBoton` (ADR-031). */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SeguirBoton } from "@/components/seguir-boton";
import { type Follow, useDejarDeSeguir, useFollows, useSeguir } from "@/hooks/use-follows";
import { registrarEvento } from "@/lib/analytics";
import { followKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
import { montar, partida, pedidas, respuesta, servir, SIN_RESPUESTA } from "./entorno";

vi.mock("@/lib/toast", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));

const CPV: Follow = {
  id: 1,
  target_type: "cpv",
  target_id: "72260000",
  kind: "seguir",
  visibility: "private",
  created_at: "2026-09-01T00:00:00Z",
};

describe("useFollows", () => {
  it("pide sólo el tipo de la pantalla, sin los descartes, y cachea una lista por tipo", async () => {
    const fetchMock = servir((url) => ({ items: url.includes("cpv") ? [CPV] : [] }));

    const { client, result } = montar(() => [useFollows("cpv").data, useFollows("empresa").data]);
    await waitFor(() => expect(result.current).toEqual([[CPV], []]));

    expect(pedidas(fetchMock).map(partida)).toEqual([
      ["GET /api/v1/follows", { target_type: "cpv", kind: "seguir" }],
      ["GET /api/v1/follows", { target_type: "empresa", kind: "seguir" }],
    ]);
    expect(client.getQueryData(followKeys.lista("cpv", "seguir"))).toEqual([CPV]);
    expect(client.getQueryData(followKeys.lista("empresa", "seguir"))).toEqual([]);
  });
});

describe("alta y baja", () => {
  const LISTA = followKeys.lista("cpv", "seguir");

  it.each([
    [
      "seguir marca",
      useSeguir,
      [],
      [expect.objectContaining({ target_type: "cpv", target_id: "72260000", kind: "seguir" })],
    ],
    ["dejar de seguir quita la marca", useDejarDeSeguir, [CPV], []],
  ])("%s en el acto, sin esperar al servidor", async (_caso, useAlternar, antes, despues) => {
    servir(() => SIN_RESPUESTA);
    const { client, result } = montar(() => useAlternar("cpv"));
    client.setQueryData(LISTA, antes);

    act(() => result.current.mutate("72260000"));

    await waitFor(() => expect(client.getQueryData(LISTA)).toEqual(despues));
  });

  it("seguir deshace el optimismo y avisa si el servidor dice que no", async () => {
    servir(() => {
      throw new Error("offline");
    });
    const { client, result } = montar(() => useSeguir("cpv"));
    client.setQueryData(LISTA, []);

    await act(() => result.current.mutateAsync("X").catch(() => undefined));

    expect(client.getQueryData(LISTA)).toEqual([]);
    expect(toast.error).toHaveBeenCalled();
  });

  it("dejar de seguir borra por la ruta del objetivo, con el identificador escapado", async () => {
    const fetchMock = servir(() => ({}));
    const { result } = montar(() => useDejarDeSeguir("lote"));

    await act(() => result.current.mutateAsync("PA-S 2026/000058#2"));

    expect(pedidas(fetchMock)).toEqual(["DELETE /api/v1/follows/lote/PA-S%202026%2F000058%232?kind=seguir"]);
  });
});

describe("SeguirBoton", () => {
  it("alterna al pulsar, y dice su estado con texto, nombre accesible y aria-pressed", async () => {
    const seguidos: Follow[] = [];
    const fetchMock = servir((_url, metodo) => {
      if (metodo === "GET") return { items: seguidos };
      seguidos.push(CPV);
      return respuesta(201, CPV);
    }, []);
    render(<SeguirBoton targetType="cpv" targetId="72260000" etiqueta="el CPV 72260000" />, {
      wrapper: conProveedores(),
    });
    const boton = screen.getByRole("button");

    // Mientras carga ya dice `aria-pressed="false"`, pero está deshabilitado: el clic no haría nada.
    await waitFor(() => expect(boton).toBeEnabled());
    expect(boton).toHaveAttribute("aria-pressed", "false");
    expect(boton).toHaveTextContent("Seguir");

    fireEvent.click(boton);

    await waitFor(() => expect(boton).toHaveAttribute("aria-pressed", "true"));
    expect(boton).toHaveTextContent("Siguiendo");
    expect(boton).toHaveAccessibleName("Dejar de seguir el CPV 72260000");
    await waitFor(() => expect(pedidas(fetchMock, "/follows")).toHaveLength(3));
    expect(pedidas(fetchMock, "/follows")[1]).toBe("POST /api/v1/follows");
    // `organo_seguido` mide el trabajo por cuentas: seguir un CPV no lo es.
    expect(registrarEvento).not.toHaveBeenCalled();
  });
});
