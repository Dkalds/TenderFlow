import { describe, expect, it } from "vitest";
import { TODAS_LAS_ETIQUETAS } from "@/components/etiquetas/filtro-etiqueta";
import {
  FILTROS_VACIOS,
  SIN_RESPONSABLE,
  TODOS_LOS_RESPONSABLES,
  TOPE_TABLERO,
  consultaDelTablero,
  enlaceTablero,
  escribirFiltros,
  filtrosDeUrl,
  hayFiltros,
} from "../_lib/filtros-tablero";

describe("filtros del tablero", () => {
  it("sin filtros pide la página entera del tablero y nada más", () => {
    expect(hayFiltros(FILTROS_VACIOS)).toBe(false);
    expect(consultaDelTablero(FILTROS_VACIOS)).toEqual({ limit: TOPE_TABLERO });
  });

  it("traduce cada control a su parámetro de `GET /pursuits`", () => {
    const filtros = {
      q: "  nóminas ",
      etiqueta: "4",
      responsable: "9",
      plazo: "7d" as const,
      accion: "sin_accion" as const,
    };
    expect(hayFiltros(filtros)).toBe(true);
    expect(consultaDelTablero(filtros)).toEqual({
      limit: TOPE_TABLERO,
      q: "nóminas",
      etiqueta: 4,
      responsible_user_id: 9,
      plazo: "7d",
      accion: "sin_accion",
    });
  });

  it("un texto de espacios no es un filtro", () => {
    const filtros = { ...FILTROS_VACIOS, q: "   " };
    expect(hayFiltros(filtros)).toBe(false);
    expect(consultaDelTablero(filtros)).toEqual({ limit: TOPE_TABLERO });
  });

  it("los valores «todos» no viajan", () => {
    const filtros = {
      q: "",
      etiqueta: TODAS_LAS_ETIQUETAS,
      responsable: TODOS_LOS_RESPONSABLES,
      plazo: "todos" as const,
      accion: "todas" as const,
    };
    expect(consultaDelTablero(filtros)).toEqual({ limit: TOPE_TABLERO });
  });
});

describe("filtros del tablero en la URL", () => {
  it("un enlace y su lectura dicen lo mismo", () => {
    const filtros = { responsable: SIN_RESPONSABLE, plazo: "14d", accion: "vencida" } as const;
    const enlace = enlaceTablero(filtros);
    expect(enlace).toBe("/oportunidades?responsable=ninguno&plazo=14d&accion=vencida");
    expect(filtrosDeUrl(new URLSearchParams(enlace.split("?")[1]))).toEqual({
      ...filtros,
      etiqueta: TODAS_LAS_ETIQUETAS,
    });
    expect(enlaceTablero({})).toBe("/oportunidades");
  });

  it("un valor que no existe no filtra, en vez de mandarse a la API", () => {
    const { q: _q, ...vacios } = FILTROS_VACIOS;
    expect(filtrosDeUrl(new URLSearchParams("responsable=ana&etiqueta=-1&plazo=99d&accion=x"))).toEqual(vacios);
  });

  it("quitar un filtro lo saca de la URL y respeta el resto", () => {
    const query = escribirFiltros(new URLSearchParams("vista=tablero&plazo=7d&responsable=3"), {
      plazo: "todos",
      responsable: "4",
    });
    expect(query.toString()).toBe("vista=tablero&responsable=4");
  });
});
