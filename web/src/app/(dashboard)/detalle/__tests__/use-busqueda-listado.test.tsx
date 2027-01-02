/** `busqueda_realizada` del listado: una vez por combinación de filtros con respuesta, en tramos. */
import { renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";

const { registrarEvento } = vi.hoisted(() => ({ registrarEvento: vi.fn() }));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento,
}));

import { useBusquedaListado } from "../_hooks/use-busqueda-listado";
import { estadoDeConsulta } from "../_lib/en-plazo/estado";

const evento = (filtros: string, con_resultados = "si") => [
  "busqueda_realizada",
  { superficie: "listado", con_resultados, filtros },
];
const montar = (consulta: string, cuantas: number | null) =>
  renderHook((props) => useBusquedaListado(estadoDeConsulta(props.consulta), props.cuantas), {
    initialProps: { consulta, cuantas },
  });

it("mide la búsqueda al llegar la respuesta, con el tramo de filtros y sin repetir", () => {
  const consulta = "provincia=Sevilla&procedimiento=1&importe_max=5";
  const { rerender } = montar(consulta, null);
  expect(registrarEvento).not.toHaveBeenCalled();

  rerender({ consulta, cuantas: 12 });
  expect(registrarEvento.mock.calls).toEqual([evento("3+")]);
  // Ordenar, agrupar o cambiar de columnas es la misma búsqueda; buscar lo mismo entre las cerradas, otra.
  rerender({ consulta: `${consulta}&orden=cierre&cols=importe`, cuantas: 12 });
  expect(registrarEvento).toHaveBeenCalledTimes(1);
  rerender({ consulta: `${consulta}&plazo=cerradas`, cuantas: 0 });
  expect(registrarEvento.mock.calls[1]).toEqual(evento("3+", "no"));
});

it("los dos extremos de un tramo son un filtro", () => {
  montar("fecha_desde=2026-01-01&fecha_hasta=2026-06-30&provincia=Sevilla", 3);
  expect(registrarEvento.mock.calls).toEqual([evento("1-2")]);
});

it("abrir la tabla sin filtros no es buscar", () => {
  montar("", 900);
  expect(registrarEvento).not.toHaveBeenCalled();
});
