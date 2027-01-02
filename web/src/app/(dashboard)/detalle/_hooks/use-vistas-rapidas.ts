import { useMemo } from "react";
import { pasa } from "../_lib/en-plazo/filtros";
import { vistasDe, vistaSobre } from "../_lib/en-plazo/vistas";
import type { Mesa } from "./use-mesa";

/** Las vistas fijas: si están puestas, lo que deja pulsarlas y con cuántas. `null`, mientras no se sabe. */
export function useVistasRapidas(mesa: Mesa) {
  const { estado, todas, filas, filtros, hoy } = mesa;
  const { plazo } = estado;
  const sinCuenta = mesa.cargando || mesa.buscando || mesa.error != null || mesa.volverABuscar != null;
  return useMemo(
    () =>
      vistasDe(todas, hoy, plazo).map((vista) => {
        // La cuenta sigue a lo que se prueba; lo que se pulsa, a lo aplicado.
        const { con } = vistaSobre(vista, filtros);
        const { puesta, deja } = vistaSobre(vista, estado.filtros);
        const n = sinCuenta ? null : filas.filter((fila) => pasa(fila, con)).length;
        return { nombre: vista.nombre, puesta, deja, n };
      }),
    [todas, filas, filtros, estado.filtros, hoy, plazo, sinCuenta],
  );
}
