"use client";

/**
 * La frase y las cifras de «Contratos». Las cifras vienen de
 * `GET /pursuits/cartera/resumen` y no de sumar la lista (ADR-014): qué es un
 * contrato vivo es una regla de la API.
 */
import type { CarteraResumen } from "@/hooks/use-cartera";
import type { cabeceraContratos } from "../../_lib/contratos";
import { formatCompactCurrency, formatNumber } from "@/lib/utils";
import { CifraBanda, CifrasBanda, FraseBanda } from "../banda";

export function ContratosTitular({
  cabecera: { primera, segunda, espera, detalle },
  resumen,
}: {
  cabecera: ReturnType<typeof cabeceraContratos>;
  /** Sin él (falló su petición) no hay cifras: la lista sigue sirviendo. */
  resumen: CarteraResumen | undefined;
}) {
  const sinRenovacion = resumen?.sin_renovacion_preparada ?? 0;
  return (
    <div className="flex flex-col gap-x-9 gap-y-3 xl:flex-row xl:justify-between">
      <div className="max-w-3xl">
        <FraseBanda primera={primera} segunda={segunda} espera={espera} />
        {detalle ? <p className="text-tf-lede mt-1.5 font-normal text-pretty">{detalle}</p> : null}
      </div>
      {resumen?.contratos_vivos ? (
        <div className="flex-none">
          <CifrasBanda>
            <CifraBanda
              rotulo="en ejecución"
              valor={formatCompactCurrency(resumen.importe_en_ejecucion_eur)}
              detalle="Importe adjudicado de los contratos vivos"
            />
            <CifraBanda
              rotulo={resumen.vencen_6_meses === 1 ? "termina antes de 6 meses" : "terminan antes de 6 meses"}
              valor={formatNumber(resumen.vencen_6_meses)}
              detalle={`Suman ${formatCompactCurrency(resumen.vencen_6_meses_importe_eur)}`}
            />
          </CifrasBanda>
          {sinRenovacion > 0 ? (
            <p className="text-tf-meta text-sol mt-1 xl:text-right">
              {formatNumber(sinRenovacion)} sin renovación preparada
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
