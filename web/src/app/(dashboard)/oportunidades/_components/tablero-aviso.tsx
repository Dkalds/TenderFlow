"use client";

import { Aviso } from "@/components/console/panel";
import { formatNumber } from "@/lib/utils";
import { hayFiltros, type FiltrosTablero } from "../_lib/filtros-tablero";

/**
 * Lo que la pantalla tiene que decir de su universo (ADR-014): cuántas casan con
 * los filtros, que el río sigue siendo de toda la organización, qué cuenta el
 * plazo y si lo que se ve es parcial. Sin filtros y sin recorte, nada.
 */
export function TableroAviso({
  filtros,
  total,
  cargadas,
  onLimpiar,
}: {
  filtros: FiltrosTablero;
  total: number;
  cargadas: number;
  onLimpiar: () => void;
}) {
  const parcial = total > cargadas;
  const filtrado = hayFiltros(filtros);
  const porPlazo = filtros.plazo !== "todos";
  const porAccion = filtros.accion !== "todas";
  if (!filtrado && !parcial) return null;
  return (
    <Aviso
      tone={parcial ? "warning" : "info"}
      variant="banda"
      className="flex-none"
      action={
        filtrado ? (
          <button
            type="button"
            onClick={onLimpiar}
            className="tf-pressable diana-tactil text-primary font-semibold hover:underline"
          >
            Quitar filtros
          </button>
        ) : undefined
      }
    >
      {filtrado
        ? `${formatNumber(total)} ${total === 1 ? "oportunidad casa" : "oportunidades casan"} con los filtros. El río es de toda la organización.`
        : `Hay ${formatNumber(total)} oportunidades.`}
      {(porPlazo || porAccion) &&
        ` ${porPlazo ? (porAccion ? "El plazo y la acción solo cuentan" : "El plazo solo cuenta") : "La próxima acción solo cuenta"} las abiertas sin presentar.`}
      {filtros.importe !== "todos" &&
        " Van sin precio ofertado ni presupuesto sin IVA; las que no se presentaron a tiempo no cuentan."}
      {parcial &&
        ` Se ven las ${formatNumber(cargadas)} con actividad más reciente y puede faltar alguna que venza pronto: acota con los filtros para ver el resto.`}
    </Aviso>
  );
}
