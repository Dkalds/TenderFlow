"use client";

/**
 * La frase y las cifras de «Contratos». Las cifras vienen de
 * `GET /pursuits/cartera/resumen` y no de sumar la lista (ADR-014): qué es un
 * contrato vivo es una regla de la API.
 */
import { CifraBanda, CifrasBanda, FraseBanda } from "@/components/layout/banda";
import { Button } from "@/components/ui/button";
import { formatCompactCurrency, formatNumber } from "@/lib/utils";
import type { DatosContratos } from "../cartera-view";

export function ContratosTitular({ datos }: { datos: DatosContratos }) {
  const {
    cabecera: { primera, segunda, espera, detalle },
    resumen,
    recargarResumen,
  } = datos;
  const sinRenovacion = resumen?.sin_renovacion_preparada ?? 0;
  return (
    <div className="flex flex-col gap-x-9 gap-y-3 xl:flex-row xl:justify-between">
      <div className="max-w-4xl">
        <FraseBanda primera={primera} segunda={segunda} espera={espera} />
        {detalle ? <p className="text-tf-lede mt-1.5 font-normal text-pretty">{detalle}</p> : null}
      </div>
      {resumen ? null : (
        // Sin el resumen no hay cifras; la lista sigue sirviendo.
        <div role="alert" className="flex flex-none items-center gap-3 self-start">
          <p className="text-tf-body font-normal">No se pudieron cargar las cifras</p>
          <Button type="button" variant="outline" size="sm" className="diana-tactil" onClick={recargarResumen}>
            Reintentar
          </Button>
        </div>
      )}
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
              nota={sinRenovacion > 0 ? `${formatNumber(sinRenovacion)} sin renovación preparada` : null}
              espera
            />
          </CifrasBanda>
        </div>
      ) : null}
    </div>
  );
}
