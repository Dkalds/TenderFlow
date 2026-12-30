/**
 * `useSeguimiento` y `SeguirBoton` como control único (ADR-031 §C): cada tipo
 * se lee y se escribe por su endpoint, y solo se pide la fuente que toca. Si
 * todo fuera a `follows`, el favorito del Radar no saldría en «Mi watchlist» y
 * el órgano seguido en Mercado no avisaría a nadie.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ComponentProps } from "react";
import { describe, expect, it, vi } from "vitest";
import { SeguirBoton } from "@/components/seguir-boton";
import { fuenteDe } from "@/hooks/use-seguimiento";
import { registrarEvento } from "@/lib/analytics";
import { conProveedores } from "@/test/proveedores";
import { org, partida, pedidas, respuesta, servir, SIN_RESPUESTA } from "./entorno";

vi.mock("@/lib/toast", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));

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
    ["organo", "seguir", "cuentas"],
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

describe("SeguirBoton sobre un órgano: la cuenta de la organización activa", () => {
  const ORGANO = "AYUNTAMIENTO DE ALCALÁ";
  const ALCALA = { id: 7, organization_id: 21, nombre: "Ayuntamiento de Alcalá" };
  const ORGANO_EN_EQUIPO = { organo: ORGANO, organization_id: "21" };

  /** Como la API: lo que contesta `GET /cuentas` depende de las altas y bajas anteriores. */
  function pintarOrgano(siguiendo: boolean, organizaciones: unknown = [org(21)]) {
    const cuentas = siguiendo ? [ALCALA] : [];
    const fetchMock = servir((_url, metodo) => {
      if (metodo === "GET") return cuentas;
      if (metodo === "POST") return respuesta(201, cuentas[cuentas.push(ALCALA) - 1]);
      cuentas.length = 0;
      return respuesta(204);
    }, organizaciones);
    pintar({ targetType: "organo", targetId: ORGANO, etiqueta: "el órgano Alcalá", variante: "icono" });
    return fetchMock;
  }

  it("pregunta a /cuentas por su nombre, y dejar de seguir quita ese órgano y no la cuenta entera", async () => {
    const fetchMock = pintarOrgano(true);

    await waitFor(() => expect(boton()).toHaveAttribute("aria-pressed", "true"));
    expect(boton()).toHaveAccessibleName("Dejar de seguir el órgano Alcalá");
    expect(pedidas(fetchMock, "/cuentas").map(partida)).toEqual([["GET /api/v1/cuentas", ORGANO_EN_EQUIPO]]);

    await waitFor(() => expect(boton()).toBeEnabled());
    fireEvent.click(boton());

    await waitFor(() =>
      expect(pedidas(fetchMock, "DELETE").map(partida)).toEqual([
        ["DELETE /api/v1/cuentas/por-organo", ORGANO_EN_EQUIPO],
      ]),
    );
    await waitFor(() => expect(boton()).toHaveAttribute("aria-pressed", "false"));
    expect(registrarEvento).toHaveBeenCalledWith("organo_seguido", { accion: "dejar_de_seguir" });
    expect(pedidas(fetchMock, "/follows")).toEqual([]);
  });

  it("seguir da de alta la cuenta del equipo y lo mide una vez", async () => {
    const fetchMock = pintarOrgano(false);

    await waitFor(() => expect(boton()).toBeEnabled());
    expect(boton()).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(boton());

    await waitFor(() =>
      expect(vi.mocked(registrarEvento).mock.calls).toEqual([["organo_seguido", { accion: "seguir" }]]),
    );
    expect(pedidas(fetchMock, "POST")).toEqual(["POST /api/v1/cuentas?organization_id=21"]);
    await waitFor(() => expect(boton()).toHaveAttribute("aria-pressed", "true"));
    expect(pedidas(fetchMock, "/follows")).toEqual([]);
  });

  it("no se puede pulsar mientras no se sabe la organización: lo seguiría en la personal", async () => {
    const fetchMock = pintarOrgano(false, SIN_RESPUESTA);

    await waitFor(() => expect(pedidas(fetchMock, "/organizations")).toHaveLength(1));
    expect(boton()).toBeDisabled();
    expect(pedidas(fetchMock, "/cuentas")).toEqual([]);
  });
});
