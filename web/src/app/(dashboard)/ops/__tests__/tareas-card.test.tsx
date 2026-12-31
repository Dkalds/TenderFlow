/** Tareas automáticas: qué se dice de cada una, qué versión se sirve y lanzar con confirmación. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { formatDateTime } from "@/lib/utils";
import { respuesta } from "@/test/respuesta-api";

const { toast } = vi.hoisted(() => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/toast", () => ({ toast }));

import { TareasCard } from "../_components/ejecuciones/tareas-card";
import type { Tarea, Versiones } from "../_hooks/use-tareas";
import { escrituras, fallo, montarOps } from "./montar-ops";

const tarea = (nombre: string, cambios: Partial<Tarea> = {}): Tarea => ({
  workflow: "pliegos.yml",
  nombre,
  que_hace: "Lo que hace.",
  cada: "cada día",
  lanzable: true,
  leida: true,
  deshabilitada: false,
  atrasada: false,
  en_curso_desde: null,
  ultima_at: "2026-12-30T05:00:00+00:00",
  resultado: "bien",
  url: "https://github.com/x/y/actions/runs/1",
  ...cambios,
});

const ENTREGA: NonNullable<Versiones["entrega"]> = {
  commit: "nuevo01",
  at: "2026-12-31T08:00:00+00:00",
  en_curso: false,
  resultado: "bien",
  url: "https://github.com/x/y/actions/runs/9",
};
const AL_DIA: Versiones = { api: "nuevo01", mcp: "nuevo01", integrado: "nuevo01", entrega: ENTREGA };

const montar = (
  tareas: Tarea[] = [tarea("Leer pliegos")],
  { github = "ok", versiones = AL_DIA, alLanzar = {} as unknown } = {},
) =>
  montarOps(<TareasCard />, (_url, metodo) =>
    metodo === "POST" ? alLanzar : { github, consultado_at: "2026-12-31T10:00:00+00:00", tareas, versiones },
  );

const filaDe = async (nombre: string) => within((await screen.findByText(nombre)).closest("tr")!);
const versiones = async () => within(await screen.findByRole("region", { name: "Versiones en producción" }));

afterEach(() => vi.unstubAllEnvs());

describe("TareasCard", () => {
  it.each<[string, Partial<Tarea>, string]>([
    ["que fue bien", {}, "Bien"],
    ["que falló", { resultado: "fallo" }, "Falló"],
    ["cuyo rojo puede no ser suyo", { resultado: "fallo", texto_si_falla: "Falló una parte" }, "Falló una parte"],
    ["que fue bien y tiene texto para el rojo", { texto_si_falla: "Falló una parte" }, "Bien"],
    ["que se saltó siempre", { resultado: "omitida" }, "Omitida"],
    ["que nunca ha corrido", { ultima_at: null, resultado: null, url: null }, "Aún no ha corrido"],
    ["desactivada", { deshabilitada: true }, "Desactivada"],
    ["en marcha", { en_curso_desde: "2026-12-31T09:00:00+00:00" }, "En marcha"],
    ["atrasada", { atrasada: true }, "Lleva demasiado sin correr"],
    ["de la que GitHub no contestó", { leida: false, resultado: null, ultima_at: null, url: null }, "Sin dato"],
  ])("de una %s lo dice", async (_caso, cambios, texto) => {
    montar([tarea("Leer pliegos", cambios)]);
    expect((await filaDe("Leer pliegos")).getByText(texto)).toBeInTheDocument();
  });

  it("nombra arriba las que fallaron y las atrasadas, y calla las desactivadas", async () => {
    montar([
      tarea("Una", { workflow: "a.yml", resultado: "fallo" }),
      tarea("Dos", { workflow: "b.yml", atrasada: true }),
      tarea("Tres", { workflow: "c.yml", resultado: "fallo", deshabilitada: true }),
      tarea("Cuatro", { workflow: "d.yml", resultado: "fallo", texto_si_falla: "Encontró algo crítico o falló" }),
    ]);

    expect(await screen.findByText("Falló la última vez: «Una».")).toBeInTheDocument();
    expect(screen.getByText("«Cuatro», la última vez: encontró algo crítico o falló.")).toBeInTheDocument();
    expect(screen.getByText("Lleva demasiado sin correr: «Dos».")).toBeInTheDocument();
  });

  it("de una en marcha dice desde cuándo y cómo acabó la anterior", async () => {
    const desde = "2026-12-31T09:00:00+00:00";
    montar([tarea("Leer pliegos", { en_curso_desde: desde, resultado: "fallo", texto_si_falla: "Falló una parte" })]);

    const fila = await filaDe("Leer pliegos");
    expect(fila.getByRole("link")).toHaveTextContent(`Desde el ${formatDateTime(desde)}`);
    expect(fila.getByText(/La anterior: falló una parte,/)).toBeInTheDocument();
  });

  it.each([
    ["sin_conexion", /no está conectada con GitHub/],
    ["sin_respuesta", /GitHub no responde o no acepta la credencial de la consola/],
  ])("con GitHub %s lo dice y no pinta ninguna en verde", async (github, aviso) => {
    const sinDato = { leida: false, resultado: null, ultima_at: null, url: null };
    montar([tarea("Leer pliegos", sinDato)], {
      github,
      versiones: { api: "nuevo01", mcp: null, integrado: null, entrega: null },
    });

    expect(await screen.findByText(aviso)).toBeInTheDocument();
    expect(screen.queryByText("Bien")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Lanzar/ })).not.toBeInTheDocument();
    expect((await versiones()).getByText(/no hay con qué comparar/)).toBeInTheDocument();
  });

  it("si la API falla lo dice en el panel", async () => {
    montarOps(<TareasCard />, fallo);
    expect(await screen.findByText("No se pudieron cargar las tareas automáticas")).toBeInTheDocument();
  });
});

describe("Lanzar una tarea", () => {
  it("solo escribe después de confirmar en la fila", async () => {
    const fetchMock = montar(undefined, { alLanzar: { workflow: "pliegos.yml", detalle: "En la cola." } });

    fireEvent.click(await screen.findByRole("button", { name: "Lanzar «Leer pliegos»" }));
    expect(escrituras(fetchMock)).toEqual([]);
    const confirmar = within(screen.getByRole("group", { name: "¿Lanzar «Leer pliegos»?" }));
    expect(confirmar.getByRole("button", { name: "Cancelar" })).toHaveFocus();
    fireEvent.click(confirmar.getByRole("button", { name: "Sí, lanzar ahora" }));

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("En la cola."));
    expect(escrituras(fetchMock).map(([metodo, ruta]) => [metodo, ruta])).toEqual([
      ["POST", "/api/v1/admin/tareas/pliegos.yml/lanzar"],
    ]);
    expect(await screen.findByRole("button", { name: "Lanzar «Leer pliegos»" })).toBeInTheDocument();
  });

  it("si GitHub lo rechaza enseña el motivo, no «error del servidor»", async () => {
    const detail = "GitHub no ha aceptado el lanzamiento.";
    montar(undefined, { alLanzar: respuesta(502, { detail }) });

    fireEvent.click(await screen.findByRole("button", { name: "Lanzar «Leer pliegos»" }));
    fireEvent.click(screen.getByRole("button", { name: "Sí, lanzar ahora" }));

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        "No se ha lanzado la tarea",
        expect.objectContaining({ description: detail }),
      ),
    );
  });

  it.each<[string, Partial<Tarea>]>([
    ["no se lanza desde aquí", { lanzable: false }],
    ["está en marcha", { en_curso_desde: "2026-12-31T09:00:00+00:00" }],
    ["está desactivada", { deshabilitada: true }],
  ])("no ofrece el botón si %s", async (_caso, cambios) => {
    montar([tarea("Leer pliegos", cambios)]);
    expect((await filaDe("Leer pliegos")).queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("Versiones en producción", () => {
  it("con todo en la última lo dice, y nombra solo lo que se sabe", async () => {
    vi.stubEnv("NEXT_PUBLIC_COMMIT", "");
    montar(undefined, { versiones: AL_DIA });
    expect((await versiones()).getByText("La API y el MCP sirven el último cambio integrado.")).toBeInTheDocument();
    expect((await versiones()).getByText("sin dato")).toBeInTheDocument();
  });

  it.each<[string, Partial<NonNullable<Versiones["entrega"]>> | null, RegExp]>([
    ["en marcha", { en_curso: true, resultado: null }, /La API sirve otra versión\. Hay una entrega en marcha/],
    ["fallida", { resultado: "fallo" }, /La última entrega falló y no todo llegó a publicarse\. Mira la ejecución\.$/],
    [
      "buena de ese mismo cambio",
      {},
      /puede ser normal\. También puede que alguien haya vuelto a una versión anterior\.$/,
    ],
    ["buena de un cambio anterior", { commit: "viejo01" }, /todavía no se ha entregado/],
    ["desconocida", null, /No se sabe cómo fue la última entrega/],
  ])("si la API lleva otra y la entrega es %s, lo explica", async (_caso, cambios, texto) => {
    vi.stubEnv("NEXT_PUBLIC_COMMIT", "nuevo01");
    montar(undefined, {
      versiones: { ...AL_DIA, api: "viejo01", entrega: cambios && { ...ENTREGA, ...cambios } },
    });
    expect((await versiones()).getByText(texto)).toBeInTheDocument();
  });

  it("si solo la web lleva otra no sugiere una vuelta atrás", async () => {
    vi.stubEnv("NEXT_PUBLIC_COMMIT", "viejo01");
    montar(undefined, { versiones: AL_DIA });
    expect((await versiones()).getByText(/^La web sirve otra versión\. .* puede ser normal\.$/)).toBeInTheDocument();
  });
});
