"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";

import { EnlaceIr, REJILLA_DATOS } from "@/components/console/panel";
import { Pista } from "@/components/ui/pista";
import { Th } from "@/components/ui/table";
import { medidas } from "@/lib/medidas";
import { hrefFichaOrgano } from "@/lib/organos";
import { cn } from "@/lib/utils";
import { baja, mil, pct, pctEntero, POCAS, suma, type Ambito } from "../_lib/cifras";
import {
  competencia,
  dondeSeCompra,
  nombreOrgano,
  presupuesto,
  prisa,
  quienCompra,
  rotuloTramo,
  titularPanorama,
} from "../_lib/panorama";
import { CurvaMensual } from "./curva-mensual";
import { Vista } from "./estados";
import { Barra, BotonEnPlazo, Frase, Pie, type PropsVista } from "./piezas";
import { Pocas } from "./pocas";

function Seccion({ titulo, nota, children }: { titulo: string; nota: string; children?: React.ReactNode }) {
  return (
    <section className="bg-card min-w-0 px-4 py-5 md:px-7 md:py-6">
      <h3 className="font-display text-tf-title text-balance">{titulo}</h3>
      {nota && <p className="text-tf-body text-muted-foreground mt-1 text-pretty">{nota}</p>}
      {children}
    </section>
  );
}

/** Cuántas hay de cada presupuesto. Con una tecnología elegida, la raya es el reparto de todas. */
function Presupuestos({ ambito, todo }: { ambito: Ambito; todo: Ambito }) {
  const { titulo, nota, total } = presupuesto(ambito, todo);
  const comparada = ambito !== todo;
  const cuotas = ({ tramos }: Ambito) => {
    const todas = suma(tramos.map((t) => t.licitaciones)) || 1;
    return tramos.map((t) => t.licitaciones / todas);
  };
  const suyas = cuotas(ambito);
  const deTodas = cuotas(todo);
  const tope = Math.max(...suyas, ...(comparada ? deTodas : []));
  const tipico = ambito.presupuesto_tipico;
  if (tipico == null) return <Seccion titulo={titulo} nota={nota} />;
  const suTramo = ambito.tramos.findIndex(({ hasta }) => hasta == null || tipico < hasta);
  const alto = (cuota: number) => `${(100 * cuota) / (tope || 1)}%`;
  return (
    <Seccion titulo={titulo} nota={nota}>
      <ul className="mt-5 flex gap-1 md:gap-2">
        {ambito.tramos.map((tramo, i) => {
          const detalle =
            `El ${pct(100 * suyas[i])} de las que dicen su presupuesto` +
            (comparada ? `. En toda la tecnología, el ${pct(100 * deTodas[i])}` : "");
          return (
            <Pista key={tramo.desde ?? 0} contenido={detalle}>
              <li className="min-w-0 flex-1 text-center">
                <span className="text-tf-meta font-medium">{mil(tramo.licitaciones)}</span>
                <span
                  aria-hidden="true"
                  className="border-border relative mt-1 flex h-32 items-end justify-center border-b"
                >
                  <span
                    ref={medidas({ height: alto(suyas[i]) })}
                    className={cn("w-full max-w-16 rounded-t-sm", i === suTramo ? "bg-primary" : "bg-primary-ramp-3")}
                  />
                  {comparada && (
                    <span
                      ref={medidas({ bottom: alto(deTodas[i]) })}
                      className="bg-foreground absolute h-0.5 w-full max-w-19"
                    />
                  )}
                </span>
                <span className="text-tf-micro text-muted-foreground mt-1.5 block min-h-[3lh] md:min-h-[2lh]">
                  <span className="@max-3xl:hidden">{rotuloTramo(tramo)}</span>
                  <span className="@3xl:hidden">{rotuloTramo(tramo, true)}</span>
                </span>
                <span className="sr-only">{detalle}</span>
              </li>
            </Pista>
          );
        })}
      </ul>
      <p className="text-tf-meta text-muted-foreground mt-2.5 flex flex-wrap gap-x-5 gap-y-1">
        <span className="flex items-center gap-1.5">
          <span aria-hidden="true" className="bg-primary size-3 rounded-sm" />
          Donde cae el presupuesto típico
        </span>
        {comparada && (
          <span className="flex items-center gap-1.5">
            <span aria-hidden="true" className="bg-foreground h-0.5 w-4" />
            Toda la tecnología
          </span>
        )}
        <span>{total}</span>
      </p>
    </Seccion>
  );
}

const OFERTAS = { 1: "Una sola", 2: "Dos", 3: "Tres o cuatro", 5: "Cinco o más" } as const;

function Ofertas({ ambito, todo }: { ambito: Ambito; todo: Ambito }) {
  const { titulo, nota } = competencia(ambito, todo);
  const tope = Math.max(...ambito.ofertas.map((o) => o.contratos));
  if (ambito.una_oferta_pct == null) return <Seccion titulo={titulo} nota={nota} />;
  return (
    <Seccion titulo={titulo} nota={nota}>
      <table className="text-tf-body mt-4 w-full table-fixed">
        <thead>
          <tr>
            <Th className="w-[31%] pb-1 text-left">Ofertas</Th>
            <Th className="pb-1 text-left">Contratos</Th>
            <Th className="w-[27%] pb-1 text-right">El precio baja</Th>
          </tr>
        </thead>
        <tbody>
          {ambito.ofertas.map(({ desde, contratos, baja_mediana: cuanto }) => (
            <tr key={desde} className="h-10">
              <th scope="row" className="text-left font-normal">
                {OFERTAS[desde]}
              </th>
              <td>
                <span className="flex items-center gap-2">
                  <Barra valor={contratos} tope={tope} className="h-3 w-3/5" />
                  {pctEntero((100 * contratos) / (ambito.contratos || 1))}
                </span>
              </td>
              <td className={cn("text-right", cuanto == null && "text-muted-foreground")}>
                {cuanto == null ? (contratos ? "pocos casos" : "sin casos") : baja(cuanto)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Seccion>
  );
}

/** Una lista corta con su barra. La fila entera es el enlace. */
function Lista({ filas }: { filas: readonly { clave: string; n: number; destino: React.ReactNode }[] }) {
  return (
    <ul className="divide-divider-subtle mt-3 divide-y">
      {filas.map(({ clave, n, destino }) => (
        <li
          key={clave}
          className="group text-tf-body relative grid min-h-11 grid-cols-[minmax(0,1fr)_24%_2.75rem] items-center gap-3 py-1.5 @3xl:min-h-10 @3xl:grid-cols-[minmax(0,1fr)_34%_3rem]"
        >
          {destino}
          <Barra valor={n} tope={filas[0].n} />
          <span className="text-right font-medium">{mil(n)}</span>
        </li>
      ))}
    </ul>
  );
}

const FILA_ENLACE =
  "group-hover:text-primary line-clamp-2 text-left underline-offset-4 transition-colors duration-110 after:absolute after:inset-0 group-hover:underline";

function Organos({ ambito }: { ambito: Ambito }) {
  return (
    <Seccion {...quienCompra(ambito)}>
      <Lista
        filas={(ambito.organos_principales ?? []).map(({ organo, licitaciones }) => ({
          clave: organo,
          n: licitaciones,
          destino: (
            <Link href={hrefFichaOrgano(organo)} className={FILA_ENLACE}>
              {nombreOrgano(organo)}
            </Link>
          ),
        }))}
      />
      <EnlaceIr
        href={`/organos?${new URLSearchParams({ vista: "todos", ...(ambito.grupo !== "todo" && { tecnologia: ambito.codigo }) })}`}
        className="mt-3"
      >
        Verlos en Órganos
      </EnlaceIr>
    </Seccion>
  );
}

function Comunidades({ ambito, onTerritorio }: { ambito: Ambito; onTerritorio: PropsVista["onTerritorio"] }) {
  const { titulo, nota, filas } = dondeSeCompra(ambito);
  return (
    <Seccion titulo={titulo} nota={nota}>
      <Lista
        filas={filas.map(({ ccaa, actual }) => ({
          clave: ccaa,
          n: actual,
          destino: (
            <button type="button" onClick={() => onTerritorio(ccaa)} className={cn(FILA_ENLACE, "cursor-pointer")}>
              {ccaa}
            </button>
          ),
        }))}
      />
      <button
        type="button"
        onClick={() => onTerritorio(null)}
        className="diana-tactil text-tf-meta text-primary hover:text-foreground mt-3 inline-flex cursor-pointer items-center gap-1 font-medium transition-colors"
      >
        Abrir el mapa
        <ArrowRight className="h-3.5 w-3.5 flex-none" aria-hidden="true" />
      </button>
    </Seccion>
  );
}

/** Cuánto se publica, por cuánto, con qué competencia, quién lo compra y dónde. */
export function Panorama({ mercado, ambito, onTerritorio }: PropsVista) {
  const todo = mercado.ambitos[0];
  const hayCifras = ambito.actual >= POCAS;
  return (
    <Vista
      banda={
        <>
          <div className="flex flex-wrap items-end gap-x-8 gap-y-5 px-4 pt-5 md:px-6 md:pt-8">
            <Frase titular={titularPanorama(ambito, todo, mercado.meses)} />
            <div className="flex flex-col gap-3 max-md:w-full md:items-end">
              {ambito.en_plazo > 0 && <BotonEnPlazo ambito={ambito} cuantas={ambito.en_plazo} />}
              <p className="text-tf-body text-rail-foreground">{prisa(ambito, mercado.cierre_pronto)}</p>
            </div>
          </div>
          {hayCifras ? (
            <CurvaMensual key={ambito.codigo} meses={mercado.meses} porMes={ambito.por_mes} />
          ) : (
            <div className="h-8" />
          )}
        </>
      }
    >
      {hayCifras ? (
        <div className={cn(REJILLA_DATOS, "@4xl:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]")}>
          <Presupuestos ambito={ambito} todo={todo} />
          <Ofertas ambito={ambito} todo={todo} />
          <Organos ambito={ambito} />
          <Comunidades ambito={ambito} onTerritorio={onTerritorio} />
        </div>
      ) : (
        <Pocas ambito={ambito} />
      )}
      <Pie mercado={mercado} ambito={ambito} vista="panorama" />
    </Vista>
  );
}
