"use client";

/** Las filas del histórico de una empresa. Por debajo de `lg` cada contrato es una ficha de tres líneas. */

import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { Pista } from "@/components/ui/pista";
import { Skeleton } from "@/components/ui/skeleton";
import { nombreCortoOrgano } from "@/lib/organo";
import { cn, EMPTY, formatCurrency, formatNumber, formatPercent } from "@/lib/utils";

import { CABECERA, CELDA } from "@/app/(dashboard)/competencia/_components/competidores/piezas";
import { fraseOfertas } from "@/app/(dashboard)/competencia/_lib/analisis";
import { diaCorto } from "@/app/(dashboard)/competencia/_lib/tramo";

import { CeldaPresupuesto } from "./company-award-presupuesto";
import { type CompanyAward, cpvFamilyLabel } from "./company-profile-types";

const COLUMNAS = 7;
const FILAS_CARGANDO = 5;

const fechaDe = (c: CompanyAward) => (c.fecha_adjudicacion ? diaCorto(c.fecha_adjudicacion) : "Sin fecha");

export function TablaContratos({ contratos }: { contratos: readonly CompanyAward[] | undefined }) {
  return (
    <table className="tf-tnum w-full">
      <caption className="sr-only">Contratos ganados por la empresa</caption>
      <thead className="max-lg:sr-only">
        <tr className="border-border border-b">
          <th scope="col" className={cn(CABECERA, "w-[22%] text-left")}>
            Organismo
          </th>
          <th scope="col" className={cn(CABECERA, "text-left")}>
            Qué ha ganado
          </th>
          <th scope="col" className={cn(CABECERA, "text-left")}>
            Fecha
          </th>
          <th scope="col" className={cn(CABECERA, "text-right")}>
            Presupuesto
          </th>
          <th scope="col" className={cn(CABECERA, "text-right")}>
            Adjudicado
          </th>
          <th scope="col" className={cn(CABECERA, "text-right")}>
            Baja
          </th>
          <th scope="col" className={cn(CABECERA, "text-right")}>
            Ofertas
          </th>
        </tr>
      </thead>
      <tbody>
        {!contratos ? (
          Array.from({ length: FILAS_CARGANDO }, (_, i) => (
            <tr key={i}>
              <td colSpan={COLUMNAS} className={CELDA}>
                <Skeleton className="h-9 w-full" />
              </td>
            </tr>
          ))
        ) : !contratos.length ? (
          <tr>
            <td colSpan={COLUMNAS} className="text-muted-foreground h-28 px-3 text-center">
              Ningún contrato coincide con estos filtros.
            </td>
          </tr>
        ) : (
          // Dos lotes del mismo expediente pueden coincidir en fecha e importe.
          contratos.map((c, i) => <Contrato key={`${c.licitacion_id}-${i}`} contrato={c} />)
        )}
      </tbody>
    </table>
  );
}

function Contrato({ contrato: c }: { contrato: CompanyAward }) {
  const organo = c.organo_contratacion;
  return (
    <tr className="border-divider border-b align-top last:border-0 max-lg:grid max-lg:grid-cols-[minmax(0,1fr)_auto] max-lg:py-1.5">
      <th scope="row" className={cn(CELDA, "text-left font-medium max-lg:pb-0")}>
        <Pista contenido={organo}>
          <span className="line-clamp-2">{organo ? nombreCortoOrgano(organo) : "Sin organismo"}</span>
        </Pista>
        {c.ccaa ? (
          <span className="text-tf-meta text-muted-foreground block font-normal max-lg:hidden">{c.ccaa}</span>
        ) : null}
      </th>
      <td className={cn(CELDA, "max-lg:order-3 max-lg:col-span-2 max-lg:pt-0.5")}>
        <EnlaceFicha
          idExterno={c.licitacion_id}
          className="decoration-muted-foreground/60 hover:decoration-foreground line-clamp-3 underline underline-offset-4 lg:line-clamp-2"
        >
          {c.titulo ?? c.licitacion_id}
        </EnlaceFicha>
        {c.cpv ? (
          <span className="text-tf-meta text-muted-foreground mt-0.5 block max-lg:hidden">
            {cpvFamilyLabel(c.cpv.slice(0, 2))}
          </span>
        ) : null}
        <span className="text-tf-body text-muted-foreground mt-0.5 block lg:hidden">
          {fechaDe(c)}, {fraseOfertas(c.n_ofertas_recibidas)}. Baja:{" "}
          {c.baja_pct == null ? "no comparable" : formatPercent(c.baja_pct)}
        </span>
      </td>
      <td className={cn(CELDA, "whitespace-nowrap max-lg:hidden")}>{fechaDe(c)}</td>
      <CeldaPresupuesto award={c} />
      <td className={cn(CELDA, "text-right font-medium whitespace-nowrap max-lg:order-2 max-lg:pb-0")}>
        {formatCurrency(c.importe_adjudicado)}
      </td>
      <td
        className={cn(
          CELDA,
          "text-right whitespace-nowrap max-lg:hidden",
          c.baja_pct == null && "text-muted-foreground",
        )}
      >
        {c.baja_pct == null ? "no comparable" : formatPercent(c.baja_pct)}
      </td>
      <td className={cn(CELDA, "text-right max-lg:hidden")}>
        {c.n_ofertas_recibidas == null ? EMPTY : formatNumber(c.n_ofertas_recibidas)}
      </td>
    </tr>
  );
}
