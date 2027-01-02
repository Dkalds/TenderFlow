import { describe, expect, it } from "vitest";
import { TODAS_LAS_ETIQUETAS } from "@/components/etiquetas/filtro-etiqueta";
import {
  FILTROS_VACIOS,
  SIN_RESPONSABLE,
  TOPE_TABLERO,
  consultaDelTablero,
  cuantosFiltros,
  enlaceTablero,
  escribirFiltros,
  filtrosDeUrl,
  hayFiltros,
} from "../_lib/filtros-tablero";

describe("filtros del tablero", () => {
  it.each([
    ["sin filtros", FILTROS_VACIOS],
    ["con un texto de espacios", { ...FILTROS_VACIOS, q: "   " }],
  ])("%s pide la página entera del tablero y nada más", (_caso, filtros) => {
    expect(hayFiltros(filtros)).toBe(false);
    expect(consultaDelTablero(filtros)).toEqual({ limit: TOPE_TABLERO });
  });

  it("traduce cada control a su parámetro de `GET /pursuits`", () => {
    const filtros = {
      q: "  nóminas ",
      etiqueta: "4",
      responsable: "9",
      plazo: "7d" as const,
      accion: "sin_accion" as const,
      importe: "sin_importe" as const,
    };
    expect(hayFiltros(filtros)).toBe(true);
    expect(cuantosFiltros(filtros)).toBe(6);
    expect(consultaDelTablero(filtros)).toEqual({
      limit: TOPE_TABLERO,
      q: "nóminas",
      etiqueta: 4,
      responsible_user_id: 9,
      plazo: "7d",
      accion: "sin_accion",
      sin_importe: true,
    });
    expect(consultaDelTablero({ ...FILTROS_VACIOS, importe: "presentadas_sin_importe" })).toEqual({
      limit: TOPE_TABLERO,
      sin_importe: true,
      status: "submitted",
    });
  });
});

describe("filtros del tablero en la URL", () => {
  it("un enlace y su lectura dicen lo mismo", () => {
    const filtros = {
      responsable: SIN_RESPONSABLE,
      plazo: "14d",
      accion: "vencida",
      importe: "sin_importe",
    } as const;
    const enlace = enlaceTablero(filtros);
    expect(enlace).toBe("/oportunidades?responsable=ninguno&plazo=14d&accion=vencida&importe=sin_importe");
    expect(filtrosDeUrl(new URLSearchParams(enlace.split("?")[1]))).toEqual({
      ...filtros,
      etiqueta: TODAS_LAS_ETIQUETAS,
    });
    expect(enlaceTablero({})).toBe("/oportunidades");
  });

  it("un valor que no existe no filtra, en vez de mandarse a la API", () => {
    const { q: _q, ...vacios } = FILTROS_VACIOS;
    expect(filtrosDeUrl(new URLSearchParams("responsable=ana&etiqueta=-1&plazo=99d&accion=x&importe=0"))).toEqual(
      vacios,
    );
  });

  it("quitar un filtro lo saca de la URL y respeta el resto", () => {
    const query = escribirFiltros(new URLSearchParams("vista=tablero&plazo=7d&responsable=3"), {
      plazo: "todos",
      responsable: "4",
    });
    expect(query.toString()).toBe("vista=tablero&responsable=4");
  });
});
