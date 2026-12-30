import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { jsonResponse } from "@/hooks/__tests__/fetch-call";
import { DlqCard } from "../_components/ejecuciones/dlq-card";
import { escrituras, montarOps } from "./montar-ops";

const LISTADO = {
  estado: "abiertas",
  items: [
    {
      id: 7,
      fuente: "placsp",
      scope: "atom",
      error_type: "TimeoutError",
      error_message: "read timeout",
      retry_count: 2,
      created_at: "2026-09-18T10:00:00+00:00",
    },
  ],
  resumen: [{ fuente: "placsp", scope: "atom", n: 3, retries: 2 }],
  resumen_errores: [
    { error_type: "UndefinedColumn", n: 36, abiertas: 2, agotadas: 34 },
    { error_type: "TimeoutError", n: 1, abiertas: 1, agotadas: 0 },
  ],
};

const montar = () =>
  montarOps(<DlqCard />, (url, metodo) => {
    if (metodo !== "POST") return LISTADO;
    const hecho = url.endsWith("/descartar") ? { descartada: true } : { reencolada: true };
    return { id: 7, estado_previo: "abierta", detalle: "Hecho", ...hecho };
  });

const boton = (name: RegExp | string) => screen.getByRole("button", { name });

afterEach(() => vi.unstubAllGlobals());

describe("DlqCard", () => {
  it("lista las entradas y dice de qué está hecha la cola, agotadas incluidas", async () => {
    montar();
    expect(await screen.findByText("placsp")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText(/read timeout/)).toBeInTheDocument();

    const resumen = screen.getByRole("list", { name: "Entradas sin resolver por tipo de error" });
    expect(resumen).toHaveTextContent("UndefinedColumn");
    expect(resumen).toHaveTextContent("36");
    // Las agotadas no salen en «abiertas», pero siguen en la cola.
    expect(boton(/Agotadas\s*34/)).toBeInTheDocument();
    expect(boton(/Abiertas\s*3/)).toBeInTheDocument();
  });

  it.each([
    [/Reencolar la entrada 7/, /Confirmar reencolado de la entrada 7/, "/api/v1/admin/dlq/7/reintentar"],
    [/Descartar la entrada 7/, /Confirmar descarte de la entrada 7/, "/api/v1/admin/dlq/7/descartar"],
  ])("%s solo escribe después de confirmar", async (accion, confirmacion, ruta) => {
    const fetchMock = montar();

    fireEvent.click(await screen.findByRole("button", { name: accion }));
    expect(escrituras(fetchMock)).toEqual([]);

    fireEvent.click(boton(confirmacion));
    await waitFor(() => expect(escrituras(fetchMock)[0]?.slice(0, 2)).toEqual(["POST", ruta]));
  });

  it("mientras se confirma una acción no se ofrece la otra", async () => {
    // Con las dos a la vista, el segundo clic de una confirmación podía caer
    // en la acción que no se estaba mirando.
    montar();
    fireEvent.click(await screen.findByRole("button", { name: /Reencolar la entrada 7/ }));

    expect(boton(/Confirmar reencolado de la entrada 7/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Descartar la entrada 7/ })).not.toBeInTheDocument();

    fireEvent.click(boton("Cancelar"));
    expect(boton(/Reencolar la entrada 7/)).toBeInTheDocument();
    expect(boton(/Descartar la entrada 7/)).toBeInTheDocument();
  });

  it("sin permisos de admin lo dice en vez de enseñar un error crudo", async () => {
    montarOps(<DlqCard />, () => jsonResponse({ detail: "Admin required." }, 403));
    expect(await screen.findByText("Sólo los administradores pueden ver y reencolar la DLQ.")).toBeInTheDocument();
  });
});
