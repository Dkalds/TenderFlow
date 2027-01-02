"use client";

/** Todas las empresas que ganan, para buscarlas, ordenarlas y llevárselas. */

import * as React from "react";
import { Eye, Search } from "lucide-react";

import { PanelEmpty } from "@/components/console/panel";
import { EnlaceDeclararNif } from "@/components/enlace-declarar-nif";
import { ExportPopover } from "@/components/export-popover";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { IndicadorOrden } from "@/components/ui/indicador-orden";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useSortToggle } from "@/hooks/use-sort-toggle";
import { medidas } from "@/lib/medidas";
import { nombreCortoTecnologia } from "@/lib/tecnologias";
import { cn, EMPTY, formatNumber, formatPercent } from "@/lib/utils";

import { filterBySearch } from "../../_hooks/competidores-tabla";
import type { Competitor } from "../../_hooks/competidores-types";
import type { Competencia } from "../../_hooks/use-competencia";
import { esUnaDe } from "../../_hooks/vigilados";
import { nombreEmpresa } from "../../_lib/nombre-empresa";
import { bajaDe, cuotaDe, sumaPublicada } from "../../_lib/resumen-empresa";
import { cambioDe, type Columna, ordenar, primerSentido } from "../../_lib/tabla";
import { diaCorto } from "../../_lib/tramo";
import { CABECERA, CELDA, NombreEmpresa, PAPEL, Seccion } from "./piezas";

const PRIMERAS = 12;
const SOLO_ANCHA = "max-lg:hidden";
const conSigno = (n: number) => (n > 0 ? `+${formatNumber(n)}` : formatNumber(n));

const ORDENES: readonly { value: Columna; label: string }[] = [
  { value: "importe", label: "Adjudicado" },
  { value: "count", label: "Contratos" },
  { value: "cambio", label: "Cambio" },
  { value: "baja", label: "Baja media" },
  { value: "ultima", label: "Último contrato" },
  { value: "nombre", label: "Nombre" },
];

export function Tabla({
  competencia: { data, empresas, elegida, vigiladas, tuyas, sinNifPropio, propios, tramo },
  onPulsar,
}: {
  competencia: Competencia;
  onPulsar: (nombre: string) => void;
}) {
  const [busca, setBusca] = React.useState("");
  const [todas, setTodas] = React.useState(false);
  const { sortKey, sortDir, toggleSort } = useSortToggle<Columna>("importe", "desc", primerSentido);
  const campo = React.useRef<HTMLInputElement>(null);

  const total = data?.total_empresas ?? empresas.length;
  // La API manda las 500 mayores: con más, la tabla dice cuántas son.
  const completa = empresas.length >= total;
  const buscadas = filterBySearch([...empresas], busca.trim());
  const ordenadas = ordenar(buscadas, sortKey, sortDir);
  const esTuya = (e: Competitor) => tuyas != null && esUnaDe(e, tuyas);
  // La tuya sale siempre: si va la 57, detrás de las primeras y con su puesto.
  const filas = todas || busca.trim() ? ordenadas : ordenadas.filter((e, i) => i < PRIMERAS || esTuya(e));
  const comparado = data?.anterior != null && tramo.antes != null;
  const mayorCuota = Math.max(0, ...empresas.map((e) => e.cuota));
  const cuantas = completa ? formatNumber(total) : `${formatNumber(empresas.length)} mayores`;

  const cabecera = (columna: Columna, texto: string, className?: string) => (
    <th
      scope="col"
      aria-sort={sortKey === columna ? (sortDir === "asc" ? "ascending" : "descending") : "none"}
      className={cn(CABECERA, className)}
    >
      <button
        type="button"
        onClick={() => toggleSort(columna)}
        className={cn(
          "group hover:text-foreground inline-flex cursor-pointer items-center gap-1 transition-colors",
          // Sobre cifras, la flecha va por dentro: por fuera empujaba el rótulo.
          columna !== "nombre" && "flex-row-reverse",
          sortKey === columna && "text-foreground font-semibold",
        )}
      >
        {texto}
        <IndicadorOrden direccion={sortKey === columna ? sortDir : null} />
      </button>
    </th>
  );

  return (
    <Seccion
      // Neutro a propósito: entre ellas puede estar la tuya.
      titulo={total === 1 ? "La única empresa que gana aquí" : `Las ${formatNumber(total)} empresas que ganan aquí`}
      extra={
        <div className="flex flex-wrap items-center gap-2 max-md:w-full">
          <div className="relative max-md:basis-full">
            <Search
              className="text-muted-foreground pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2"
              aria-hidden="true"
            />
            <Input
              ref={campo}
              type="search"
              data-search-input
              aria-label="Buscar empresa o NIF"
              placeholder="Buscar empresa o NIF"
              value={busca}
              onChange={(e) => setBusca(e.target.value)}
              className="bg-card h-11 pl-9 md:h-10 md:w-64"
            />
          </div>
          <ExportPopover extraParams={{ recurso: "competidores", ...propios }} label="Exportar competidores" />
        </div>
      }
    >
      <div className={cn(PAPEL, "px-2 pt-1.5")}>
        <div className="flex items-center gap-2 px-2 pt-1 pb-2 lg:hidden">
          <span id="orden-empresas" className="text-tf-body text-muted-foreground flex-none">
            Ordenar por
          </span>
          <Select value={sortKey} onValueChange={(valor) => toggleSort(valor as Columna)}>
            <SelectTrigger aria-labelledby="orden-empresas" className="h-11 w-auto min-w-40 gap-2">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {ORDENES.filter((o) => comparado || o.value !== "cambio").map((o) => (
                <SelectItem key={o.value} value={o.value}>
                  {o.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button
            variant="outline"
            className="size-11"
            aria-label={`Invertir el orden, ahora ${sortDir === "asc" ? "ascendente" : "descendente"}`}
            onClick={() => toggleSort(sortKey)}
          >
            <IndicadorOrden direccion={sortDir} />
          </Button>
        </div>
        {filas.length ? (
          <table className="tf-tnum w-full">
            <thead className="max-lg:sr-only">
              <tr className="border-border border-b">
                {cabecera("nombre", "Empresa", "text-left")}
                {cabecera("importe", "Adjudicado", "text-right")}
                <th scope="col" className={cn(CABECERA, SOLO_ANCHA, "w-1/6 text-left")}>
                  Cuota
                </th>
                {cabecera("count", "Contratos", cn(SOLO_ANCHA, "text-right"))}
                {comparado ? cabecera("cambio", "Frente a antes", cn(SOLO_ANCHA, "text-right")) : null}
                {cabecera("baja", "Baja media", cn(SOLO_ANCHA, "text-right"))}
                <th scope="col" className={cn(CABECERA, SOLO_ANCHA, "text-left")}>
                  Gana con
                </th>
                {cabecera("ultima", "Último", cn(SOLO_ANCHA, "text-right"))}
              </tr>
            </thead>
            <tbody>
              {filas.map((e) => {
                const baja = bajaDe(e);
                const cambio = comparado ? cambioDe(e) : null;
                return (
                  <tr
                    key={e.nombre}
                    className={cn("border-divider border-b last:border-0", e === elegida && "bg-primary-selected")}
                  >
                    <th scope="row" className={cn(CELDA, "text-left font-normal")}>
                      <span className="flex items-baseline gap-3">
                        <span className="text-tf-meta text-muted-foreground w-6 flex-none text-right">{e.puesto}</span>
                        <span className="min-w-0">
                          <NombreEmpresa onPulsar={() => onPulsar(e.nombre)}>{nombreEmpresa(e.nombre)}</NombreEmpresa>{" "}
                          {esTuya(e) ? (
                            <Badge size="sm" variant="info" className="align-middle">
                              Tu empresa
                            </Badge>
                          ) : null}
                          {esUnaDe(e, vigiladas) ? (
                            <>
                              <Eye className="text-primary ml-1.5 inline size-4" aria-hidden="true" />
                              <span className="sr-only"> La vigilas</span>
                            </>
                          ) : null}
                          <span className="text-tf-meta text-muted-foreground block lg:hidden">
                            {e.count === 1 ? "1 contrato" : `${formatNumber(e.count)} contratos`}
                            {cambio ? ` (${conSigno(cambio)})` : ""},{" "}
                            {baja == null ? "baja con pocos datos" : `baja ${formatPercent(baja)}`}
                          </span>
                        </span>
                      </span>
                    </th>
                    <td className={cn(CELDA, "text-right whitespace-nowrap")}>
                      {sumaPublicada(e.importe)}
                      {e.importe ? (
                        <span className="text-tf-meta text-muted-foreground block lg:hidden">
                          {formatPercent(e.cuota)}
                        </span>
                      ) : null}
                    </td>
                    <td className={cn(CELDA, SOLO_ANCHA)}>
                      <span className="flex items-center gap-3">
                        <span className="w-12 flex-none text-right">{formatPercent(cuotaDe(e))}</span>
                        <span aria-hidden="true" className="h-2 flex-1">
                          <span
                            ref={medidas({ width: mayorCuota ? `${(e.cuota / mayorCuota) * 100}%` : "0" })}
                            className="bg-primary block h-2 rounded-r-sm"
                          />
                        </span>
                      </span>
                    </td>
                    <td className={cn(CELDA, SOLO_ANCHA, "text-right")}>{formatNumber(e.count)}</td>
                    {comparado ? (
                      <td className={cn(CELDA, SOLO_ANCHA, "text-right")}>
                        {cambio == null ? EMPTY : conSigno(cambio)}
                      </td>
                    ) : null}
                    <td
                      className={cn(
                        CELDA,
                        SOLO_ANCHA,
                        "text-right whitespace-nowrap",
                        baja == null && "text-muted-foreground",
                      )}
                    >
                      {baja == null ? "pocos datos" : formatPercent(baja)}
                    </td>
                    <td className={cn(CELDA, SOLO_ANCHA, "text-tf-body text-muted-foreground")}>
                      {e.tecnologias?.length
                        ? e.tecnologias.map((t) => nombreCortoTecnologia(t.valor)).join(", ")
                        : EMPTY}
                    </td>
                    <td className={cn(CELDA, SOLO_ANCHA, "text-muted-foreground text-right whitespace-nowrap")}>
                      {e.ultima ? diaCorto(e.ultima) : EMPTY}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <PanelEmpty
            title={`Ninguna de las ${cuantas} se llama así.`}
            action={
              <Button
                variant="outline"
                onClick={() => {
                  setBusca("");
                  campo.current?.focus();
                }}
              >
                Borrar la búsqueda
              </Button>
            }
          />
        )}
        <div className="border-border text-tf-body text-muted-foreground flex min-h-14 flex-wrap items-center justify-between gap-3 border-t px-3 py-2">
          <span aria-live="polite">
            {formatNumber(filas.length)} de {cuantas}
            {completa ? " empresas" : `, de las ${formatNumber(total)} que ganan`}
          </span>
          {sinNifPropio ? (
            <span>
              Falta el NIF de tu empresa para señalarla aquí. <EnlaceDeclararNif className="text-tf-body" />
            </span>
          ) : tuyas && !empresas.some(esTuya) ? (
            <span>
              {completa ? "No encontramos tu empresa entre ellas." : `Tu empresa no está entre las ${cuantas}.`}
            </span>
          ) : null}
          {!busca.trim() && empresas.length > PRIMERAS && (todas || filas.length < empresas.length) ? (
            <Button variant="outline" size="sm" className="max-md:h-11" onClick={() => setTodas((v) => !v)}>
              {todas ? "Ver solo las primeras" : `Ver las ${cuantas}${completa ? " empresas" : ""}`}
            </Button>
          ) : null}
        </div>
      </div>
    </Seccion>
  );
}
