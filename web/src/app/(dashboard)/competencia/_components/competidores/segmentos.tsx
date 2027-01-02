"use client";

/** Quién domina en cada comunidad, organismo, tipo de trabajo y tecnología, y dónde gana cada empresa. */

import * as React from "react";

import { PanelEmpty, Segmented } from "@/components/console/panel";
import { Pista } from "@/components/ui/pista";
import { useFilters } from "@/lib/filters";
import { medidas } from "@/lib/medidas";
import { nombreCortoOrgano } from "@/lib/organo";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, EMPTY, formatCompactCurrency, formatNumber, formatPercent } from "@/lib/utils";

import type { HeatmapEntry } from "../../_hooks/competidores-types";
import { MINIMO_PARA_DOMINAR, zonaHhi } from "../../_hooks/mercado-segmentos";
import type { Competencia } from "../../_hooks/use-competencia";
import { type Segmento, tituloSegmentos } from "../../_lib/mercado";
import { nombreEmpresa } from "../../_lib/nombre-empresa";
import { type Empresa, MINIMO_COMPARABLES, nombreReparto } from "../../_lib/preguntas";
import { sumaPublicada } from "../../_lib/resumen-empresa";
import { CABECERA, CELDA, NombreEmpresa, PAPEL, Seccion } from "./piezas";

type Corte = Segmento["dimension"] | "cruce";

const CORTES: readonly { value: Corte; label: string }[] = [
  { value: "ccaa", label: "Comunidad" },
  { value: "organo", label: "Organismo" },
  { value: "cpv", label: "Tipo de trabajo" },
  { value: "tecnologia", label: "Tecnología" },
  { value: "cruce", label: "Empresa y comunidad" },
];
const REPARTO = { competitivo: "Abierto", moderado: "Moderado", concentrado: "Concentrado" };
const TRAMOS = ["bg-primary", "bg-primary-ramp-3", "bg-primary-ramp-2"];
const FILAS = 10;

const nombreDe = (s: Segmento) =>
  s.dimension === "organo"
    ? nombreCortoOrgano(s.valor)
    : s.dimension === "tecnologia"
      ? nombreTecnologia(s.valor)
      : s.nombre;

export function Segmentos({
  competencia: { data, empresas, tramo },
  onPulsar,
}: {
  competencia: Competencia;
  onPulsar: (nombre: string) => void;
}) {
  const [corte, setCorte] = React.useState<Corte>("ccaa");
  const cortos = React.useMemo(() => new Map(empresas.map((e) => [e.nombre, e.corto])), [empresas]);
  const corto = (nombre: string) => cortos.get(nombre) ?? nombreEmpresa(nombre);
  const todos = data?.segmentos ?? [];
  const filas = todos.filter((s) => s.dimension === corte).slice(0, FILAS);
  const empresa = (nombre: string) =>
    cortos.has(nombre) ? (
      <NombreEmpresa onPulsar={() => onPulsar(nombre)}>{corto(nombre)}</NombreEmpresa>
    ) : (
      <span className="font-medium">{corto(nombre)}</span>
    );

  return (
    <Seccion
      titulo={tituloSegmentos(todos, corto)}
      extra={<Segmented aria-label="Ver por" value={corte} onChange={setCorte} options={CORTES} />}
    >
      <div className={cn(PAPEL, "overflow-x-auto px-2 pt-1.5 pb-1")}>
        {corte === "cruce" ? (
          <Cruce celdas={data?.heatmap_ccaa ?? []} empresas={empresas} nombre={empresa} cuando={tramo.columnas[0]} />
        ) : filas.length ? (
          <Dominio filas={filas} nombre={empresa} corto={corto} rotulo={CORTES.find((c) => c.value === corte)!.label} />
        ) : (
          <PanelEmpty title="Ningún contrato trae este dato" hint="Prueba con otro corte." />
        )}
      </div>
    </Seccion>
  );
}

const bajaDelSegmento = (s: Segmento) =>
  s.comparables >= MINIMO_COMPARABLES && s.baja_media != null ? formatPercent(s.baja_media) : null;
/** El reparto, solo con los contratos que pide el titular para decir que alguien domina. */
const hhiDelSegmento = (s: Segmento) => (s.count >= MINIMO_PARA_DOMINAR ? s.hhi : null);

function Dominio({
  filas,
  nombre,
  corto,
  rotulo,
}: {
  filas: readonly Segmento[];
  nombre: (empresa: string) => React.ReactNode;
  corto: (empresa: string) => string;
  rotulo: string;
}) {
  return (
    <table className="tf-tnum w-full">
      <thead className="max-lg:sr-only">
        <tr className="border-border border-b">
          <th scope="col" className={cn(CABECERA, "w-1/5 text-left")}>
            {rotulo}
          </th>
          <th scope="col" className={cn(CABECERA, "text-right")}>
            Contratos
          </th>
          <th scope="col" className={cn(CABECERA, "text-right")}>
            Adjudicado
          </th>
          <th scope="col" className={cn(CABECERA, "w-[38%] pl-7 text-left")}>
            Quién domina
          </th>
          <th scope="col" className={cn(CABECERA, "text-left")}>
            Reparto
          </th>
          <th scope="col" className={cn(CABECERA, "text-right")}>
            Baja media
          </th>
        </tr>
      </thead>
      <tbody>
        {filas.map((s) => {
          const baja = bajaDelSegmento(s);
          const hhi = hhiDelSegmento(s);
          const [primera, ...resto] = s.lideres;
          const otras = resto.filter((l) => l.cuota >= 0.5);
          return (
            // Por debajo de `lg` cada fila es una ficha: nombre e importe arriba, quién domina debajo.
            <tr
              key={s.valor}
              className="border-divider border-b last:border-0 max-lg:grid max-lg:grid-cols-[minmax(0,1fr)_auto] max-lg:py-1.5"
            >
              <th scope="row" className={cn(CELDA, "text-left font-medium max-lg:pb-0")}>
                <Pista contenido={nombreDe(s) === s.valor ? null : s.valor}>
                  <span className="line-clamp-2">{nombreDe(s)}</span>
                </Pista>
                <span className="text-tf-meta text-muted-foreground block font-normal lg:hidden">
                  {s.count === 1 ? "1 contrato" : `${formatNumber(s.count)} contratos`},{" "}
                  {hhi ? `${nombreReparto(hhi, s.count).toLowerCase()}, ` : null}
                  {baja ? `baja ${baja}` : "baja con pocos datos"}
                </span>
              </th>
              <td className={cn(CELDA, "text-right max-lg:hidden")}>{formatNumber(s.count)}</td>
              <td className={cn(CELDA, "text-right max-lg:pb-0")}>{sumaPublicada(s.importe)}</td>
              <td className={cn(CELDA, "max-lg:col-span-2 lg:pl-7")}>
                {primera ? (
                  <>
                    <div className="mb-1.5 flex flex-wrap items-baseline justify-between gap-x-3">
                      <span>
                        {nombre(primera.empresa)} {formatPercent(primera.cuota, 0)}
                      </span>
                      <span className="text-tf-meta text-muted-foreground">
                        {otras.length
                          ? otras.map((l) => `${corto(l.empresa)} ${formatPercent(l.cuota, 0)}`).join(", ")
                          : "sin más empresas"}
                      </span>
                    </div>
                    <div aria-hidden="true" className="bg-muted flex h-2.5 gap-0.5 overflow-hidden rounded-sm">
                      {s.lideres.map((l, i) => (
                        <span key={l.empresa} ref={medidas({ width: `${l.cuota}%` })} className={TRAMOS[i]} />
                      ))}
                    </div>
                  </>
                ) : (
                  <span className="text-muted-foreground">Ningún importe publicado</span>
                )}
              </td>
              <td className={cn(CELDA, "max-lg:hidden", !hhi && "text-muted-foreground")}>
                {hhi ? REPARTO[zonaHhi(hhi)] : s.hhi ? "pocos datos" : EMPTY}
              </td>
              <td className={cn(CELDA, "text-right max-lg:hidden", !baja && "text-muted-foreground")}>
                {baja ?? "pocos datos"}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

const EMPRESAS_CRUCE = 10;
const COMUNIDADES_CRUCE = 9;
/** Cada paso de intensidad, por la parte de la celda mayor; el más alto invierte el texto. */
const PASOS: readonly [number, string][] = [
  [0.5, "bg-primary-ramp-4 text-primary-foreground"],
  [0.2, "bg-primary-ramp-2"],
  [0.05, "bg-primary-ramp-1"],
  [0, "bg-primary-selected"],
];

/** La matriz en importe. Pulsar una comunidad la añade al ámbito o la quita. */
function Cruce({
  celdas,
  empresas,
  nombre,
  cuando,
}: {
  celdas: readonly HeatmapEntry[];
  empresas: readonly Empresa[];
  nombre: (empresa: string) => React.ReactNode;
  cuando: string;
}) {
  const { ccaas: delAmbito, setCcaas } = useFilters();
  const { filas, comunidades, mayor, importes } = React.useMemo(() => {
    const porCcaa = new Map<string, number>();
    const importes = new Map<string, number>();
    for (const c of celdas) {
      porCcaa.set(c.ccaa, (porCcaa.get(c.ccaa) ?? 0) + c.importe);
      importes.set(`${c.empresa}\n${c.ccaa}`, c.importe);
    }
    const conSitio = new Set(celdas.map((c) => c.empresa));
    return {
      importes,
      filas: empresas.filter((e) => conSitio.has(e.nombre)).slice(0, EMPRESAS_CRUCE),
      comunidades: [...porCcaa]
        .sort((a, b) => b[1] - a[1])
        .slice(0, COMUNIDADES_CRUCE)
        .map(([ccaa]) => ccaa),
      mayor: Math.max(0, ...celdas.map((c) => c.importe)),
    };
  }, [celdas, empresas]);

  if (!filas.length) return <PanelEmpty title="Ningún contrato dice su comunidad" hint="Prueba con otro corte." />;
  return (
    <table className="tf-tnum w-full min-w-[68rem] table-fixed">
      <caption className="sr-only">Importe adjudicado a cada empresa en cada comunidad</caption>
      <thead>
        <tr>
          <th scope="col" className={cn(CABECERA, "w-56 text-left")}>
            {cuando}
          </th>
          {comunidades.map((ccaa) => {
            const activa = delAmbito.includes(ccaa);
            return (
              <th key={ccaa} scope="col" className="p-0 text-right align-bottom">
                <Pista contenido={activa ? `Quitar ${ccaa} del ámbito` : `Ver solo ${ccaa}`}>
                  <button
                    type="button"
                    aria-pressed={activa}
                    onClick={() => setCcaas(activa ? delAmbito.filter((c) => c !== ccaa) : [...delAmbito, ccaa])}
                    className={cn(
                      "text-tf-meta hover:text-foreground w-full cursor-pointer px-3 py-2.5 text-right font-normal transition-colors",
                      activa ? "text-primary font-semibold" : "text-muted-foreground",
                    )}
                  >
                    {ccaa}
                  </button>
                </Pista>
              </th>
            );
          })}
        </tr>
      </thead>
      <tbody>
        {filas.map((e) => (
          <tr key={e.nombre}>
            <th scope="row" className={cn(CELDA, "text-left font-normal")}>
              {nombre(e.nombre)}
            </th>
            {comunidades.map((ccaa) => {
              const importe = importes.get(`${e.nombre}\n${ccaa}`);
              return (
                <td
                  key={ccaa}
                  className={cn(
                    "border-card rounded-md border-2 px-2.5 py-2 text-right whitespace-nowrap",
                    importe ? PASOS.find(([desde]) => importe / mayor >= desde)?.[1] : "text-muted-foreground",
                  )}
                >
                  {importe ? formatCompactCurrency(importe) : <span className="sr-only">Nada</span>}
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
