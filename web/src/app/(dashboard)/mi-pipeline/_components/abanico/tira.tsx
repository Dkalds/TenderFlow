"use client";

/**
 * Una tira del abanico: una columna alta desde 64 rem de contenedor y una banda
 * apilada por debajo. Un árbol, dos presentaciones: lo que cambia es el eje.
 *
 * El botón es el mismo abierta o cerrada, así que abrirla no mueve el foco. Su
 * nombre sale de lo que se ve, rótulos incluidos, para que se pueda llamar por él
 * (WCAG 2.5.3); solo el día, que se dibuja partido o abreviado, se dice aparte.
 */

import * as React from "react";
import { cn } from "@/lib/utils";
import type { AgendaContador } from "../agenda/agenda-meta";
import { claveDe } from "../agenda/agenda-meta";
import { importeDe } from "../agenda/agenda-texto";
import { claseDe, marcaDe, nombreDeTira, resumenDeTira, ROTULOS, rotuloDe } from "./abanico-texto";
import { type ClaveTira, cuentaEn, deLaTira, type Tira } from "./abanico-tiras";
import { YCuelgan } from "./ficha";
import { DibujoMarca } from "./marca";

/** El de cada día, por cuántos faltan. Escritos enteros: Tailwind los busca en el fuente. */
const COLOR_DEL_DIA = [
  "bg-sol text-sol-foreground",
  "dia-cerca-1",
  "dia-cerca-2",
  "dia-cerca-3",
  "dia-cerca-4",
  "dia-cerca-5",
  "dia-cerca-6",
  "dia-cerca-7",
  "dia-lejos-8",
  "dia-lejos-9",
  "dia-lejos-10",
  "dia-lejos-11",
  "dia-lejos-12",
  "dia-lejos-13",
  "dia-lejos-14",
  "dia-lejos-15",
];

const COLOR: Partial<Record<ClaveTira, string>> = {
  atrasado: "dia-atrasado",
  sin_fecha: "border border-dashed border-input bg-card text-card-foreground",
};

const colorDe = ({ clave, dia }: Tira) => (dia == null ? (COLOR[clave] ?? "dia-lejos-15") : COLOR_DEL_DIA[dia]);

/** El ancho se reparte por crecimiento: animarlo es el acordeón de siempre, tumbado. */
const ANCHO = "min-w-0 @5xl/abanico:basis-0";
const ANIMA = "motion-safe:transition-[flex-grow,min-width] motion-safe:duration-200 motion-safe:ease-out";

export function TiraVacia({ tira, ahora, anima }: { tira: Tira; ahora: Date; anima: boolean }) {
  const { corto, numero } = nombreDeTira(tira, ahora);
  return (
    <li
      aria-hidden="true"
      className={cn(
        "text-tf-micro flex-none rounded-xs text-center @5xl/abanico:flex-auto @5xl/abanico:rounded-md @5xl/abanico:pt-3.5",
        ANCHO,
        anima && ANIMA,
        colorDe(tira),
        numero == null
          ? "h-2.5 @5xl/abanico:h-auto @5xl/abanico:min-w-7 @5xl/abanico:grow-[0.7]"
          : "h-1.5 @5xl/abanico:h-auto @5xl/abanico:min-w-4 @5xl/abanico:grow-[0.36]",
      )}
    >
      <span
        className={cn(
          "hidden whitespace-nowrap @5xl/abanico:inline-block",
          numero == null && "rotate-180 [writing-mode:vertical-rl]",
        )}
      >
        {numero ?? corto}
      </span>
    </li>
  );
}

export function TiraDia({
  tira,
  ahora,
  abierta,
  filtro,
  anima,
  cargando,
  onAbrir,
  onKeyDown,
  children,
}: {
  tira: Tira;
  ahora: Date;
  /** Aún no se sabe qué hay: el nombre dice el día y no «nada». */
  cargando: boolean;
  abierta: boolean;
  filtro: AgendaContador | null;
  /** Se abrió con el puntero. Con el teclado no se anima. */
  anima: boolean;
  onAbrir: (tira: Tira, conPuntero: boolean) => void;
  /** Las flechas, Inicio y Fin: van de tira en tira. */
  onKeyDown: React.KeyboardEventHandler<HTMLButtonElement>;
  /** Lo que se ve dentro cuando está abierta. */
  children: React.ReactNode;
}) {
  const id = React.useId();
  return (
    <li
      className={cn(
        "@container/tira flex flex-col overflow-hidden rounded-xl",
        ANCHO,
        anima && ANIMA,
        colorDe(tira),
        abierta
          ? "@5xl/abanico:min-w-[19rem] @5xl/abanico:grow-[9.6]"
          : cn("@5xl/abanico:grow-[1.4]", tira.dia == null ? "@5xl/abanico:min-w-13" : "@5xl/abanico:min-w-7"),
      )}
    >
      <button
        type="button"
        data-tira={tira.clave}
        aria-expanded={abierta}
        aria-controls={abierta ? id : undefined}
        aria-disabled={abierta || undefined}
        onClick={(event) => !abierta && onAbrir(tira, event.detail > 0)}
        onKeyDown={onKeyDown}
        className={cn(
          "relative flex min-w-0 rounded-xl text-left focus-visible:ring-2 focus-visible:ring-current focus-visible:outline-none focus-visible:ring-inset",
          abierta
            ? "flex-none cursor-default items-end gap-4 p-4"
            : "min-h-14 flex-1 items-center gap-3 px-3.5 py-2 transition-colors @5xl/abanico:min-h-0 @5xl/abanico:flex-col @5xl/abanico:px-0.5 @5xl/abanico:py-3.5",
          // Su texto es rojo: con más rojo debajo baja de 4,5:1, así que se aclara.
          !abierta && (tira.clave === "atrasado" ? "hover:bg-card" : "hover:bg-current/6"),
        )}
      >
        <span className="sr-only">
          {resumenDeTira(tira, ahora, cargando ? null : filtro)}
          {!abierta && ". "}
        </span>
        {abierta ? <Abierta tira={tira} ahora={ahora} /> : <Cerrada tira={tira} ahora={ahora} filtro={filtro} />}
      </button>
      {abierta && (
        <div id={id} className="flex min-h-0 flex-1 flex-col @5xl/abanico:overflow-y-auto">
          <div
            className={cn(
              "mt-auto flex flex-col gap-2 px-4 pb-4 @5xl/abanico:min-w-[19rem]",
              anima && "motion-safe:animate-in motion-safe:fade-in-0",
            )}
          >
            {children}
          </div>
        </div>
      )}
    </li>
  );
}

function Abierta({ tira, ahora }: { tira: Tira; ahora: Date }) {
  const { numero, junto, largo } = nombreDeTira(tira, ahora);
  if (numero == null) {
    return (
      <span aria-hidden="true" className="font-display text-tf-hero text-balance">
        {largo}
      </span>
    );
  }
  const [semana, mes, cuanto] = junto;
  return (
    <>
      <span
        aria-hidden="true"
        className={cn(
          "font-display text-tf-dia-corto tf-tnum flex-none",
          // Con tres fichas o más, el sitio es de las fichas.
          deLaTira(tira).length < ROTULOS && "@md/tira:text-tf-dia",
        )}
      >
        {numero}
      </span>
      <span aria-hidden="true" className="text-tf-body flex min-w-0 flex-col gap-1">
        <span className="font-display text-tf-title">{semana}</span>
        <span>{mes}</span>
        <span className="font-medium">{cuanto}</span>
      </span>
    </>
  );
}

/**
 * Los rótulos salen cuando caben: la tira es un contenedor, así que lo decide su
 * ancho y no cuántas haya. Por debajo de 54 px se ven solo el número y las
 * marcas, y los rótulos siguen en el nombre accesible.
 */
const ROTULO =
  "text-tf-body truncate font-semibold @5xl/abanico:min-h-0 @5xl/abanico:rotate-180 @5xl/abanico:leading-tight @5xl/abanico:[writing-mode:vertical-rl] @5xl/abanico:@max-[3.375rem]/tira:sr-only";

function Cerrada({ tira, ahora, filtro }: { tira: Tira; ahora: Date; filtro: AgendaContador | null }) {
  const { corto, numero } = nombreDeTira(tira, ahora);
  const compromisos = deLaTira(tira);
  const cuenta = (compromiso: (typeof compromisos)[number]) => !filtro || cuentaEn(compromiso, filtro);
  // Con un contador puesto, lo que cuenta va delante: es lo que tiene que verse.
  const visibles = [...compromisos.filter(cuenta), ...compromisos.filter((uno) => !cuenta(uno))].slice(0, ROTULOS);
  return (
    <>
      <span
        aria-hidden="true"
        className="text-tf-meta flex w-16 flex-none flex-col-reverse leading-tight @5xl/abanico:w-auto @5xl/abanico:max-w-full @5xl/abanico:flex-col @5xl/abanico:items-center @5xl/abanico:gap-1 @5xl/abanico:text-center"
      >
        <span className="@5xl/abanico:@max-[3.375rem]/tira:text-tf-micro">{corto}</span>
        {numero != null && (
          <span className="font-display tf-tnum text-tf-hero @5xl/abanico:@max-[3.375rem]/tira:text-tf-lede leading-none">
            {numero}
          </span>
        )}
      </span>
      <span className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-1 @5xl/abanico:order-1 @5xl/abanico:min-h-0 @5xl/abanico:flex-nowrap @5xl/abanico:items-end @5xl/abanico:gap-0.5 @5xl/abanico:pt-4 @5xl/abanico:@max-[3.375rem]/tira:flex-col @5xl/abanico:@max-[3.375rem]/tira:items-center @5xl/abanico:@max-[3.375rem]/tira:justify-end @5xl/abanico:@max-[3.375rem]/tira:gap-2">
        {visibles.map((compromiso) => (
          <span
            key={claveDe(compromiso.item)}
            className={cn(
              "flex min-w-0 items-center gap-2 @5xl/abanico:max-h-full @5xl/abanico:flex-col-reverse",
              !cuenta(compromiso) && "opacity-40",
            )}
          >
            <span className="flex-none place-items-center @5xl/abanico:grid @5xl/abanico:size-5">
              <DibujoMarca marca={marcaDe(compromiso.item)} importe={importeDe(compromiso.item)} />
            </span>
            {cuenta(compromiso) && (
              <>
                <span className={ROTULO}>
                  {rotuloDe(compromiso.item)}
                  <span className="sr-only">, {claseDe(compromiso.item)}</span>
                </span>
                {compromiso.cuelgan.length > 0 && " "}
                <YCuelgan cuelgan={compromiso.cuelgan} />
                <span className="sr-only">. </span>
              </>
            )}
          </span>
        ))}
        {compromisos.length === 0 && <span className={ROTULO}>Nada para hoy</span>}
      </span>
      {compromisos.length > ROTULOS && (
        <span className="text-tf-meta flex-none font-semibold">
          +{compromisos.length - ROTULOS}
          <span className="sr-only"> más</span>
        </span>
      )}
    </>
  );
}
