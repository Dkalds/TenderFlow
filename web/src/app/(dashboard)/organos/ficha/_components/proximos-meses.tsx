"use client";

import * as React from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight } from "lucide-react";

import { Panel, PanelEmpty, PanelTitle, Segmented, SUPERFICIE_PANEL } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Button, buttonVariants } from "@/components/ui/button";
import { Th } from "@/components/ui/table";
import { useMediaQuery } from "@/hooks/use-media-query";
import type { FichaOrgano } from "@/hooks/use-organos";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { cn, EMPTY, formatCompactCurrency, formatDate, formatNumber } from "@/lib/utils";

import { hechosDe, type Hecho, type TipoHecho } from "../_lib/hechos";
import { AccionVencimiento } from "./accion-vencimiento";
import { LineaMeses, MarcaHecho } from "./linea-meses";

type Filtro = "todo" | TipoHecho;

const VACIO: Record<TipoHecho, string> = {
  plazo: "Ningún plazo abierto ahora.",
  vencimiento: "Ningún contrato vence en los próximos doce meses.",
};

/** Cuántas filas más trae cada «Ver más». */
const PASO = 50;

const enFrase = (n: number, uno: string, varios: string) => `${formatNumber(n)} ${n === 1 ? uno : varios}`;

const yOtras = (n: number) => (n === 1 ? "y otra empresa" : `y otras ${formatNumber(n)} empresas`);

const etiqueta = (tipo: TipoHecho, texto: string) => (
  <>
    <MarcaHecho tipo={tipo} />
    {texto}
  </>
);

/** El hecho elegido en la línea: qué es, cuándo y qué se puede hacer con él. */
function Elegido({ hechos, hecho, onElegir }: { hechos: Hecho[]; hecho: Hecho; onElegir: (clave: string) => void }) {
  const puedeEscribir = usePuedeEscribir();
  const indice = hechos.indexOf(hecho);
  const deCierre = hecho.tipo === "plazo";
  const importe =
    hecho.importe === "varios"
      ? hecho.otras > 0
        ? "cada una con su importe"
        : "varios importes"
      : hecho.importe == null
        ? "sin importe publicado"
        : formatCompactCurrency(hecho.importe);
  const quien = [hecho.empresa ?? "Adjudicatario sin publicar", hecho.otras > 0 && yOtras(hecho.otras)];
  const paso = (nombre: string, destino: Hecho | undefined, Icono: typeof ChevronLeft) => (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      className="max-md:size-11"
      aria-label={nombre}
      disabled={!destino}
      onClick={() => destino && onElegir(destino.clave)}
    >
      <Icono aria-hidden="true" />
    </Button>
  );
  return (
    <div
      role="group"
      aria-label="Elegido en la línea"
      className="border-divider mt-3.5 flex gap-x-4 gap-y-3 border-t pt-3 max-md:flex-col md:items-center"
    >
      <div aria-live="polite" className="min-w-0 flex-1">
        <div className="text-tf-meta text-muted-foreground flex items-center gap-1.5">
          <MarcaHecho tipo={hecho.tipo} />
          <span>
            {`${deCierre ? "Cierra" : "Vence"} el ${formatDate(hecho.fecha)}${hecho.estimada ? " (estimado)" : ""}`}
          </span>
        </div>
        <p className="mt-0.5 line-clamp-3 font-semibold text-pretty">
          <TituloLicitacion titulo={hecho.titulo} />
        </p>
        <p className="text-tf-meta text-muted-foreground">
          {deCierre ? importe : `${quien.filter(Boolean).join(" ")}, ${importe}`}
        </p>
      </div>
      <div className="flex flex-none items-center gap-1">
        {deCierre ? (
          <EnlaceFicha
            idExterno={hecho.licitacionId}
            className={buttonVariants({ variant: "outline", size: "sm", className: "diana-tactil" })}
          >
            Ver la licitación
          </EnlaceFicha>
        ) : (
          <AccionVencimiento
            contrato={{ licitacion_id: hecho.licitacionId, titulo: hecho.titulo }}
            puedeEscribir={puedeEscribir}
          />
        )}
        <span className="ml-auto flex">
          {paso("Anterior", hechos[indice - 1], ChevronLeft)}
          {paso("Siguiente", hechos[indice + 1], ChevronRight)}
        </span>
      </div>
    </div>
  );
}

const CELDA = "border-divider-subtle border-b px-3 py-2.5 align-top max-md:border-0 max-md:p-0";

function Fila({ hecho, conOrgano }: { hecho: Hecho; conOrgano: boolean }) {
  const deCierre = hecho.tipo === "plazo";
  return (
    <tr className="max-md:border-divider-subtle max-md:grid max-md:grid-cols-[1fr_auto] max-md:gap-x-3 max-md:gap-y-0.5 max-md:border-b max-md:px-4 max-md:py-3">
      <td className={cn(CELDA, "max-md:text-tf-meta max-md:text-muted-foreground md:pl-5")}>
        <span className="flex items-baseline gap-2">
          <span className="translate-y-px">
            <MarcaHecho tipo={hecho.tipo} />
          </span>
          <span>
            <span className="md:sr-only">{deCierre ? "Cierra el " : "Vence el "}</span>
            {formatDate(hecho.fecha)}
            {hecho.estimada && <span className="text-muted-foreground"> (estimado)</span>}
          </span>
        </span>
      </td>
      <th scope="row" className={cn(CELDA, "text-left font-normal max-md:order-1 max-md:col-span-2")}>
        <EnlaceFicha idExterno={hecho.licitacionId} className="diana-tactil hover:text-primary block font-medium">
          <span className="line-clamp-2">
            <TituloLicitacion titulo={hecho.titulo} />
          </span>
        </EnlaceFicha>
        {conOrgano && <span className="text-tf-meta text-muted-foreground line-clamp-1">{hecho.organo}</span>}
      </th>
      <td
        className={cn(
          CELDA,
          "text-muted-foreground max-md:text-tf-meta max-md:order-2 max-md:col-span-2",
          // En estrecho no hay cabecera que diga de quién es la columna.
          deCierre && "max-md:sr-only",
        )}
      >
        {deCierre ? (
          "Aún sin adjudicar"
        ) : hecho.empresa && hecho.empresaId != null ? (
          <Link
            href={`/competencia/empresa/${hecho.empresaId}`}
            className="hover:text-primary line-clamp-2 underline-offset-4 hover:underline"
          >
            {hecho.empresa}
          </Link>
        ) : (
          (hecho.empresa ?? EMPTY)
        )}
        {hecho.otras > 0 && <span className="text-tf-meta block">{yOtras(hecho.otras)}</span>}
      </td>
      <td className={cn(CELDA, "max-md:text-tf-meta text-right whitespace-nowrap md:pr-5")}>
        {hecho.importe === "varios" ? (
          <span className="text-muted-foreground">Varios</span>
        ) : (
          formatCompactCurrency(hecho.importe)
        )}
      </td>
    </tr>
  );
}

function ListaHechos({ hechos, alEntrar, conOrgano }: { hechos: Hecho[]; alEntrar: number; conOrgano: boolean }) {
  const [deMas, setDeMas] = React.useState(0);
  const cuantos = alEntrar + deMas;
  const quedan = hechos.length - cuantos;
  return (
    <div className={cn(SUPERFICIE_PANEL, "relative overflow-hidden")}>
      <table
        aria-label="Lo que cierra y lo que vence"
        className="text-tf-body w-full border-separate border-spacing-0 tabular-nums max-md:block md:table-fixed"
      >
        <thead className="max-md:sr-only">
          <tr className="[&>th]:border-divider [&>th]:border-b [&>th]:py-2.5">
            <Th className="pr-3 pl-5 text-left md:w-[21%]">Fecha</Th>
            <Th className="px-3 text-left">Licitación o contrato</Th>
            <Th className="px-3 text-left md:w-[24%]">Lo tiene ahora</Th>
            <Th className="pr-5 pl-3 text-right md:w-[15%]">Importe</Th>
          </tr>
        </thead>
        <tbody className="max-md:block">
          {hechos.slice(0, cuantos).map((hecho) => (
            <Fila key={hecho.clave} hecho={hecho} conOrgano={conOrgano} />
          ))}
        </tbody>
      </table>
      {quedan > 0 && (
        <button
          type="button"
          onClick={() => setDeMas(deMas + PASO)}
          className="text-tf-meta text-primary hover:bg-primary-hover h-11 w-full font-medium transition-colors focus-visible:-outline-offset-2"
        >
          Ver {formatNumber(Math.min(PASO, quedan))} más
        </button>
      )}
    </div>
  );
}

/**
 * Lo que le pasa al órgano en doce meses: los plazos que cierran y los contratos que
 * vencen, en la línea y en la lista. El filtro vale para las dos.
 */
export function ProximosMeses({ ficha }: { ficha: FichaOrgano }) {
  const [filtro, setFiltro] = React.useState<Filtro>("todo");
  const [clave, setClave] = React.useState<string>();
  const ancha = useMediaQuery("(min-width: 48rem)");
  const id = React.useId();
  const hechos = React.useMemo(() => hechosDe(ficha), [ficha]);

  const { total } = ficha.vencimientos;
  const recibidos = hechos.length - ficha.plazos.length;
  const visibles = filtro === "todo" ? hechos : hechos.filter(({ tipo }) => tipo === filtro);
  // Lo elegido puede quedarse fuera del filtro: entonces, el primero de los que se ven.
  const elegido = visibles.find((hecho) => hecho.clave === clave) ?? visibles.at(0);

  return (
    <>
      <section aria-labelledby={id}>
        <Panel>
          <PanelTitle
            as="h2"
            id={id}
            title="Próximos 12 meses"
            className="items-center max-md:gap-y-2"
            actions={
              hechos.length > 0 && (
                <Segmented<Filtro>
                  aria-label="Qué se muestra"
                  value={filtro}
                  onChange={setFiltro}
                  className="max-md:-ml-2.5 max-md:[&>button]:h-11"
                  options={[
                    { value: "todo", label: "Todo", count: formatNumber(ficha.plazos.length + total) },
                    {
                      value: "plazo",
                      label: etiqueta("plazo", "Plazos"),
                      count: formatNumber(ficha.plazos.length),
                    },
                    {
                      value: "vencimiento",
                      label: etiqueta("vencimiento", "Vencimientos"),
                      count: formatNumber(total),
                    },
                  ]}
                />
              )
            }
          />
          {hechos.length === 0 ? (
            <PanelEmpty size="linea" hint="Nada cierra ni vence en los próximos doce meses." />
          ) : elegido === undefined ? (
            <PanelEmpty size="linea" hint={filtro !== "todo" && VACIO[filtro]} />
          ) : (
            <>
              <p className="sr-only">
                {`${enFrase(ficha.plazos.length, "plazo abierto", "plazos abiertos")} y ${enFrase(total, "contrato que vence", "contratos que vencen")}`}
              </p>
              <LineaMeses hechos={visibles} elegido={elegido.clave} onElegir={setClave} ancha={ancha} />
              {recibidos < total && (
                <p className="text-tf-meta text-muted-foreground mt-1.5">
                  {`Se ven los ${formatNumber(recibidos)} contratos que antes vencen, de ${formatNumber(total)}.`}
                </p>
              )}
              <Elegido hechos={visibles} hecho={elegido} onElegir={setClave} />
            </>
          )}
        </Panel>
      </section>
      {visibles.length > 0 && (
        <ListaHechos key={filtro} hechos={visibles} alEntrar={ancha ? 8 : 5} conOrgano={ficha.organos.length > 1} />
      )}
    </>
  );
}
