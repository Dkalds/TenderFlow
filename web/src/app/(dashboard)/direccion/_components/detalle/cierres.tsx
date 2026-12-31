"use client";

/** ¿Qué pasó con cada una? Los cierres del periodo, de uno en uno y con su filtro. */
import * as React from "react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import type { Schemas } from "@/lib/api-types";
import { cn, formatCurrency, formatNumber } from "@/lib/utils";
import { comoAcabo, fechaDeCierre, pasaFiltro, type Cierre, type FiltroCierres } from "../../_lib/detalle";
import { motivoCorto } from "../../_lib/hoja";

type Cuadro = Schemas["CuadroDireccion"];

const VISIBLES = 8;

export function CierresLateral({
  cuadro,
  filtro,
  onFiltrar,
}: {
  cuadro: Cuadro;
  filtro: FiltroCierres;
  onFiltrar: (filtro: FiltroCierres) => void;
}) {
  // Los totales son los del backend: la lista puede venir recortada a los últimos.
  const opciones = [
    { clave: "todos", nombre: "Todos", n: cuadro.cierres },
    { clave: "ganados", nombre: "Ganados", n: cuadro.ganadas },
    { clave: "perdidos", nombre: "Perdidos", n: cuadro.perdidas },
  ];
  if (filtro === "sin_coste") {
    opciones.push({ clave: filtro, nombre: "Sin coste", n: cuadro.gasto_preventa?.sin_coste ?? 0 });
  } else if (!opciones.some(({ clave }) => clave === filtro)) {
    const n = cuadro.perdidas_por_motivo?.find(({ motivo }) => motivo === filtro)?.n ?? cuadro.perdidas_sin_motivo;
    opciones.push({ clave: filtro, nombre: motivoCorto(filtro), n });
  }
  return (
    <div role="group" aria-label="Filtrar los cierres" className="grid w-full grid-cols-2 gap-1 md:grid-cols-1">
      {opciones.map(({ clave, nombre, n }) => (
        <button
          key={clave}
          type="button"
          aria-pressed={clave === filtro}
          onClick={() => onFiltrar(clave)}
          className={cn(
            "text-tf-body flex min-h-11 items-center justify-between gap-3 rounded-md px-4 text-left font-semibold transition-colors",
            clave === filtro ? "bg-foreground text-background" : "bg-foreground/10 hover:bg-foreground/15",
          )}
        >
          <span>{nombre}</span>
          <span className="tf-tnum">{formatNumber(n)}</span>
        </button>
      ))}
    </div>
  );
}

const euros = (valor: number | null | undefined) => (valor == null ? "Sin dato" : formatCurrency(valor));

function FilaCierre({ cierre, anio }: { cierre: Cierre; anio: number | undefined }) {
  return (
    <tr className="border-divider border-t [&>*]:h-11 [&>*]:truncate [&>*]:pr-3 [&>:last-child]:pr-0">
      <th scope="row" className="text-left font-semibold">
        <Link href={`/oportunidades/${cierre.pursuit_id}`} className="hover:underline">
          {cierre.cliente ?? cierre.titulo}
          {cierre.cliente ? <span className="sr-only">: {cierre.titulo}</span> : null}
        </Link>
      </th>
      <td className="tf-tnum max-lg:hidden">{fechaDeCierre(cierre.cerrada, anio)}</td>
      <td>
        <span className="flex items-center gap-2">
          <span
            aria-hidden="true"
            className={cn(
              "size-3.5 flex-none rounded-full",
              cierre.ganada ? "bg-primary" : "border-muted-foreground border-2",
            )}
          />
          <span className="truncate">{comoAcabo(cierre)}</span>
        </span>
      </td>
      <td className={cn("max-xl:hidden", cierre.ganada && "text-primary font-semibold")}>
        {cierre.ganada ? "Tú" : (cierre.adjudicatarios ?? "Sin publicar")}
      </td>
      <td className="tf-tnum text-right max-md:pr-0!">{euros(cierre.oferta_eur)}</td>
      <td className="tf-tnum text-muted-foreground text-right max-md:hidden">{euros(cierre.preventa_eur)}</td>
    </tr>
  );
}

export function Cierres({ cuadro, filtro }: { cuadro: Cuadro; filtro: FiltroCierres }) {
  const [todos, setTodos] = React.useState(false);
  const lista = (cuadro.retrospectiva ?? []).filter((cierre) => pasaFiltro(cierre, filtro));
  if (lista.length === 0) {
    return (
      <p className="text-tf-body">
        {cuadro.cierres === 0
          ? "Aquí saldrá cada oferta ganada o perdida."
          : "Ninguno entre los últimos cierres del periodo."}
      </p>
    );
  }
  return (
    <>
      <table className="text-tf-body w-full table-fixed">
        <caption className="sr-only">Cierres del periodo, del más reciente al más antiguo</caption>
        <thead>
          <tr className="text-muted-foreground h-9 [&>*]:truncate [&>*]:pr-3 [&>*]:font-medium [&>:last-child]:pr-0">
            <th scope="col" className="w-[34%] text-left xl:w-[25%]">
              Cliente
            </th>
            <th scope="col" className="w-[14%] text-left max-lg:hidden xl:w-[12%]">
              Cerrada
            </th>
            <th scope="col" className="text-left">
              Cómo acabó
            </th>
            <th scope="col" className="w-[15%] text-left max-xl:hidden">
              Quién ganó
            </th>
            <th scope="col" className="w-[27%] text-right max-md:pr-0! md:w-[18%] xl:w-[13%]">
              Oferta
            </th>
            <th scope="col" className="w-[15%] text-right max-md:hidden xl:w-[12%]">
              Preventa
            </th>
          </tr>
        </thead>
        <tbody>
          {(todos ? lista : lista.slice(0, VISIBLES)).map((cierre) => (
            <FilaCierre key={cierre.pursuit_id} cierre={cierre} anio={cuadro.objetivo?.anio} />
          ))}
        </tbody>
      </table>
      {lista.length > VISIBLES ? (
        <Button
          variant="secondary"
          size="lg"
          className="mt-4 max-md:w-full"
          onClick={() => setTodos((valor) => !valor)}
        >
          {todos ? "Ver menos" : `Ver los ${formatNumber(lista.length)}`}
        </Button>
      ) : null}
    </>
  );
}
