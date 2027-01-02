/**
 * `useSeguimiento` y `SeguirBoton` como control único (ADR-031 §C): cada tipo
 * se lee y se escribe por su endpoint, y solo se pide la fuente que toca. Si
 * todo fuera a `follows`, el favorito del Radar no saldría en «Mi watchlist».
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ComponentProps } from "react";
import { describe, expect, it, vi } from "vitest";
import { SeguirBoton } from "@/components/seguir-boton";
import { fuenteDe } from "@/hooks/use-seguimiento";
import { conProveedores } from "@/test/proveedores";
import { org, partida, pedidas, servir, SIN_RESPUESTA } from "./entorno";

vi.mock("@/lib/toast", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const boton = () => screen.getByRole("button");
const pintar = (props: ComponentProps<typeof SeguirBoton>) =>
  render(<SeguirBoton {...props} />, { wrapper: conProveedores() });
/** Rutas pedidas, sin la query ni la lista de organizaciones. */
const rutas = (fetchMock: ReturnType<typeof servir>) =>
  pedidas(fetchMock)
    .map((p) => partida(p)[0])
    .filter((ruta) => !ruta.includes("/organizations"));

describe("fuenteDe", () => {
  it.each([
    ["licitacion", "seguir", "favoritos"],
    ["empresa", "seguir", "empresas"],
    ["cpv", "seguir", "follows"],
    // Un descarte no es un favorito: va por `follows` aunque sea un expediente.
    ["licitacion", "descartar", "follows"],
  ] as const)("%s + %s se lleva por %s", (tipo, kind, fuente) => {
    expect(fuenteDe(tipo, kind)).toBe(fuente);
  });
});

describe("SeguirBoton sobre un expediente", () => {
  it("lee y escribe por los favoritos, y no pide las otras fuentes", async () => {
    const fetchMock = servir(() => ({ items: [] }), [org(21)]);
    const onAlternar = vi.fn();
    pintar({ targetType: "licitacion", targetId: "LIC-1", etiqueta: "Mantenimiento SAP", onAlternar });

    await waitFor(() => expect(boton()).toBeEnabled());
    expect(boton()).toHaveAccessibleName("Seguir Mantenimiento SAP");

    fireEvent.click(boton());
    expect(onAlternar).toHaveBeenCalledWith(true);
    await waitFor(() => expect(rutas(fetchMock)).toContain("POST /api/v1/watchlist/items"));
    expect(rutas(fetchMock).filter((ruta) => !ruta.endsWith("/api/v1/watchlist/items"))).toEqual([]);
  });

  it("con más de 500 favoritos el más antiguo sigue saliendo como seguido, con el nombre de la pantalla", async () => {
    // Como la API: del más reciente al más antiguo, 500 si no se pide `limit`.
    const favoritos = Array.from({ length: 501 }, (_, i) => ({ id: 501 - i, id_externo: `LIC-${501 - i}` }));
    servir((url) => ({ items: favoritos.slice(0, Number(partida(url)[1].limit ?? 500)) }), [org(21)]);
    pintar({
      targetType: "licitacion",
      targetId: "LIC-1",
      variante: "icono",
      nombreAccesible: { seguir: "Añadir a favoritos", dejar: "Quitar de favoritos" },
    });

    // Hasta tener los favoritos no se puede pulsar: un clic antes lo seguiría otra vez.
    await waitFor(() => expect(boton()).toBeEnabled());
    expect(boton()).toHaveAccessibleName("Quitar de favoritos");
    expect(boton()).toHaveAttribute("aria-pressed", "true");
  });
});

describe("SeguirBoton sobre una empresa", () => {
  it("se enciende al pulsar, y mientras vuela otro clic no encola la baja", async () => {
    const fetchMock = servir((_url, metodo) => (metodo === "GET" ? { items: [] } : SIN_RESPUESTA), [org(21)]);
    pintar({ targetType: "empresa", targetId: "7", nombreAccesible: "visible" });
    await waitFor(() => expect(boton()).toBeEnabled());

    fireEvent.click(boton());
    await waitFor(() => expect(boton()).toHaveAttribute("aria-pressed", "true"));
    expect(boton()).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(boton());
    expect(rutas(fetchMock).filter((ruta) => !ruta.startsWith("GET"))).toEqual(["POST /api/v1/competitive/watchlist"]);
  });

  it("alterna el grupo de identidades equivalentes por la vigilancia de empresas", async () => {
    const fetchMock = servir(() => ({ items: [] }), [org(21)]);
    pintar({
      targetType: "empresa",
      targetId: "7",
      equivalentes: ["7", "8"],
      icono: "ojo",
      nombreAccesible: "visible",
      textos: { seguir: "Vigilar empresa", siguiendo: "Vigilando" },
    });

    await waitFor(() => expect(boton()).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Vigilar empresa" }));

    const ALTA = "POST /api/v1/competitive/watchlist";
    await waitFor(() => expect(rutas(fetchMock).filter((ruta) => ruta === ALTA)).toHaveLength(2));
    expect(rutas(fetchMock).filter((ruta) => !ruta.endsWith("/api/v1/competitive/watchlist"))).toEqual([]);
  });
});
