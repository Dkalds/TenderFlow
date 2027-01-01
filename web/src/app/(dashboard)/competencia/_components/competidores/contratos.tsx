"use client";

/** Lo último que han ganado y lo que se les acaba: los dos movimientos sobre los que se puede actuar. */

import Link from "next/link";
import type { ReactNode } from "react";

import { PanelEmpty, PanelError, PanelLoading } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { Badge } from "@/components/ui/badge";
import { nombreCortoOrgano } from "@/lib/organo";
import { esMarco, ETIQUETA_SISTEMA } from "@/lib/sistema-contratacion";
import { cn, formatCompactCurrency } from "@/lib/utils";

import { drillDownIds } from "../../_hooks/competidores-tabla";
import type { Competencia } from "../../_hooks/use-competencia";
import { TOPE_VENCIMIENTOS, useVencimientos, type Vencimiento } from "../../_hooks/use-vencimientos";
import { fraseUltimoMes, fraseVencen } from "../../_lib/mercado";
import { nombreEmpresa } from "../../_lib/nombre-empresa";
import { esEstimada, esSuyo } from "../../_lib/resumen-empresa";
import { diaCorto } from "../../_lib/tramo";
import { NombreEmpresa, PAPEL, Seccion } from "./piezas";

const ULTIMOS = 9;
const VENCIMIENTOS = 8;

interface Props {
  competencia: Competencia;
  onPulsar: (nombre: string) => void;
}

/** Un contrato que se acaba; si es un marco, lo dice: de él cuelgan contratos de varias empresas. */
export function FilaVencimiento({ vencimiento: v, children }: { vencimiento: Vencimiento; children: ReactNode }) {
  return (
    <Fila
      fecha={v.fecha_fin_efectiva ? diaCorto(v.fecha_fin_efectiva) : "Sin fecha"}
      nota={esEstimada(v) ? "estimada" : "publicada"}
      importe={v.importe_adjudicado}
      titulo={
        <span className="flex flex-wrap items-center gap-x-2">
          <EnlaceFicha
            idExterno={v.licitacion_id}
            className="decoration-muted-foreground/60 hover:decoration-foreground font-medium underline underline-offset-4"
          >
            {v.organo_contratacion ? nombreCortoOrgano(v.organo_contratacion) : "Sin organismo"}
          </EnlaceFicha>
          {esMarco(v.sistema_contratacion) ? (
            <Badge variant="outline" size="sm">
              {ETIQUETA_SISTEMA[v.sistema_contratacion]}
            </Badge>
          ) : null}
        </span>
      }
    >
      {children}
    </Fila>
  );
}

function Fila({
  fecha,
  nota,
  titulo,
  importe,
  children,
}: {
  fecha: string;
  nota?: string;
  titulo: ReactNode;
  importe: number | null | undefined;
  children: ReactNode;
}) {
  return (
    <li className="border-divider grid grid-cols-[4.25rem_minmax(0,1fr)_auto] gap-x-3 border-b py-2.5 last:border-0 max-md:grid-cols-[3.5rem_minmax(0,1fr)_auto]">
      <span className="text-tf-body tf-tnum">
        {fecha}
        {nota ? <span className="text-tf-meta text-muted-foreground block">{nota}</span> : null}
      </span>
      <div className="min-w-0">
        {titulo}
        <div className="text-tf-body text-muted-foreground">{children}</div>
      </div>
      <span className="tf-tnum font-medium whitespace-nowrap">{formatCompactCurrency(importe)}</span>
    </li>
  );
}

export function UltimosGanados({ competencia: { data, empresas }, onPulsar }: Props) {
  const ultimos = (data?.ultimos ?? []).slice(0, ULTIMOS);
  const cortos = new Map(empresas.map((e) => [e.nombre, e.corto]));
  return (
    <Seccion titulo="Lo último que han ganado" nota={data ? fraseUltimoMes(data, empresas) : null}>
      <div className={cn(PAPEL, "px-4.5 py-1")}>
        {ultimos.length ? (
          <ol>
            {ultimos.map((c, i) => (
              <Fila
                // La misma empresa puede ganar varios lotes de un expediente.
                key={`${c.licitacion_id}-${i}`}
                fecha={c.fecha ? diaCorto(c.fecha) : "Sin fecha"}
                importe={c.importe}
                titulo={
                  cortos.has(c.empresa) ? (
                    <NombreEmpresa onPulsar={() => onPulsar(c.empresa)}>{cortos.get(c.empresa)}</NombreEmpresa>
                  ) : (
                    <span className="font-medium">{nombreEmpresa(c.empresa)}</span>
                  )
                }
              >
                <p className="line-clamp-3 md:line-clamp-2">
                  <EnlaceFicha idExterno={c.licitacion_id} className="hover:text-foreground transition-colors">
                    {c.titulo}
                  </EnlaceFicha>
                  {c.organo ? ` · ${nombreCortoOrgano(c.organo)}` : null}
                </p>
              </Fila>
            ))}
          </ol>
        ) : (
          <PanelEmpty title="Ningún contrato con fecha" hint="Prueba con otro periodo." />
        )}
      </div>
    </Seccion>
  );
}

export function SeLesAcaba({ competencia: { empresas, propios }, onPulsar }: Props) {
  const { data, error, refetch } = useVencimientos(propios.tecnologia);
  // Los mayores, pero en el orden en el que hay que moverse.
  const proximos = (data ?? [])
    .slice(0, VENCIMIENTOS)
    .sort((a, b) => (a.fecha_fin_efectiva ?? "").localeCompare(b.fecha_fin_efectiva ?? ""));
  const porId = new Map(empresas.flatMap((e) => drillDownIds(e).map((id) => [id, e] as const)));

  return (
    <Seccion
      titulo="Lo que se les acaba"
      nota={fraseVencen(data ?? [], { tope: TOPE_VENCIMIENTOS, aLaVista: VENCIMIENTOS })}
    >
      <div className={cn(PAPEL, "px-4.5 py-1")}>
        {error && !data ? (
          <PanelError
            variant="inline"
            title="No se pudieron cargar los vencimientos"
            error={error}
            onRetry={() => void refetch()}
          />
        ) : !data ? (
          <PanelLoading height={480} className="my-3" />
        ) : !proximos.length ? (
          <PanelEmpty
            title="Ningún contrato vence en 12 meses"
            hint="Solo cuentan los que publican su duración o su fecha de fin."
          />
        ) : (
          <ol>
            {proximos.map((v, i) => {
              const empresa = v.empresa_id != null ? porId.get(v.empresa_id) : undefined;
              return (
                <FilaVencimiento key={`${v.licitacion_id}-${i}`} vencimiento={v}>
                  {/* El título cede sitio antes que quién lo tiene. */}
                  <p className="line-clamp-2 md:line-clamp-1">{v.titulo}</p>
                  {esSuyo(v) ? "Lo tiene" : "En él está"}{" "}
                  {empresa ? (
                    <NombreEmpresa onPulsar={() => onPulsar(empresa.nombre)}>{empresa.corto}</NombreEmpresa>
                  ) : v.empresa_id != null ? (
                    <Link
                      href={`/competencia/empresa/${v.empresa_id}`}
                      className="decoration-muted-foreground/60 hover:decoration-foreground font-medium underline underline-offset-4"
                    >
                      {nombreEmpresa(v.empresa ?? "otra empresa")}
                    </Link>
                  ) : (
                    nombreEmpresa(v.empresa ?? "otra empresa")
                  )}
                </FilaVencimiento>
              );
            })}
          </ol>
        )}
      </div>
    </Seccion>
  );
}
