"use client";

/** Con qué se acredita la solvencia: lo que factura, los contratos que puede enseñar y su gente. */

import * as React from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { medidas } from "@/lib/medidas";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, formatCompactCurrency, formatCurrency, formatNumber } from "@/lib/utils";
import type { OrganizationCapabilities } from "../../_hooks/use-organization-capacidad";
import type { Opcion } from "../../_lib/alcance";
import { ENLACE } from "../personas/ficha-persona";

export type Familia = "certificaciones" | "facturacion" | "referencias" | "perfiles_equipo";

interface Props {
  capacidad: OrganizationCapabilities;
  /** `null`: quien mira no puede cambiarlo. */
  onCambiar: ((familia: Familia) => void) | null;
}

export function Acredita({
  capacidad,
  pideFacturacion,
  onCambiar,
}: Omit<Props, "capacidad"> & { capacidad?: OrganizationCapabilities; pideFacturacion?: Opcion }) {
  return (
    <div className="bg-muted grid gap-x-14 gap-y-10 px-4 py-8 md:px-7 lg:grid-cols-3">
      {capacidad ? (
        <>
          <Facturacion capacidad={capacidad} pide={pideFacturacion} onCambiar={onCambiar} />
          <Referencias capacidad={capacidad} onCambiar={onCambiar} />
          <Gente capacidad={capacidad} onCambiar={onCambiar} />
        </>
      ) : (
        [0, 1, 2].map((i) => <Skeleton key={i} className="h-56 w-full rounded-md" />)
      )}
    </div>
  );
}

function Bloque({
  titulo,
  accion,
  onCambiar,
  children,
}: {
  titulo: string;
  accion: string;
  onCambiar?: () => void;
  children: React.ReactNode;
}) {
  const id = React.useId();
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-4">
      <h2 id={id} className="font-display text-tf-title md:text-tf-display font-semibold text-balance">
        {titulo}
      </h2>
      {children}
      {onCambiar ? (
        <button type="button" className={cn(ENLACE, "diana-tactil cursor-pointer self-start")} onClick={onCambiar}>
          {accion}
        </button>
      ) : null}
    </section>
  );
}

const TONO_BARRA = [
  "bg-estrato-2 dark:bg-primary-ramp-2",
  "bg-estrato-3 dark:bg-primary-ramp-3",
  "bg-estrato-5 dark:bg-primary",
];

const cuantosConcursos = (n: number) => (n === 1 ? "1 concurso" : `${n} concursos`);

/** La cifra que se propone no es la que pide cada pliego: es la que cubre esos concursos. */
function Facturacion({ capacidad, pide, onCambiar }: Props & { pide?: Opcion }) {
  const ejercicios = [...(capacidad.facturacion ?? [])].sort((a, b) => a.ejercicio - b.ejercicio).slice(-3);
  const mejor = Math.max(0, ...ejercicios.map(({ importe_eur }) => importe_eur));
  const tope = Math.max(mejor, pide?.importe ?? 0) || 1;
  const cambiar = onCambiar ? () => onCambiar("facturacion") : undefined;
  if (!ejercicios.length)
    return (
      <Bloque titulo="Lo que facturas" accion="Poner la facturación" onCambiar={cambiar}>
        <Vacio>
          Los pliegos miran el mejor de tus tres últimos años.
          {pide?.importe
            ? ` Con ${formatCompactCurrency(pide.importe)} cubrirías ${cuantosConcursos(pide.piden)} de los tuyos.`
            : null}
        </Vacio>
      </Bloque>
    );
  return (
    <Bloque
      titulo={`${formatCompactCurrency(mejor)} en tu mejor año`}
      accion="Cambiar la facturación"
      onCambiar={cambiar}
    >
      <div className="relative pt-7">
        <ul className="flex h-44 items-end gap-3">
          {ejercicios.map(({ ejercicio, importe_eur: importe }, i) => (
            <li key={ejercicio} className="flex h-full flex-1 flex-col justify-end text-center">
              <span className="text-tf-body tf-tnum pb-1.5 font-semibold">{formatCompactCurrency(importe)}</span>
              {/* 74 %: el resto del alto es la cifra y el año. */}
              <span
                ref={medidas({ height: `${(importe / tope) * 74}%` })}
                className={cn("min-h-1 rounded-t-sm", TONO_BARRA[i + 3 - ejercicios.length])}
              />
              <span className="text-tf-meta text-muted-foreground tf-tnum h-6 pt-1.5">{ejercicio}</span>
            </li>
          ))}
        </ul>
        {pide?.importe ? (
          <p
            ref={medidas({ bottom: `calc(1.5rem + ${(pide.importe / tope) * 0.74} * 11rem)` })}
            className="border-warning text-warning text-tf-body tf-tnum absolute inset-x-0 border-b-2 border-dashed pb-0.5 text-right font-medium"
          >
            Con {formatCompactCurrency(pide.importe)} cubrirías {cuantosConcursos(pide.piden)}
          </p>
        ) : null}
      </div>
    </Bloque>
  );
}

const A_LA_VISTA = 5;

function Referencias({ capacidad, onCambiar }: Props) {
  const referencias = [...(capacidad.referencias ?? [])].sort((a, b) => (b.importe_eur ?? 0) - (a.importe_eur ?? 0));
  const sugerida = capacidad.referencias_sugeridas?.[0];
  const masSugeridas = (capacidad.referencias_sugeridas?.length ?? 0) - 1;
  const tope = referencias[0]?.importe_eur || 1;
  const cambiar = onCambiar ? () => onCambiar("referencias") : undefined;
  return (
    <Bloque
      titulo="Los contratos que puedes enseñar"
      accion={referencias.length ? "Cambiar los contratos" : "Poner un contrato"}
      onCambiar={cambiar}
    >
      {sugerida ? (
        <p className="border-warning bg-sol/20 text-tf-body flex flex-wrap items-center gap-x-3 rounded-md border-2 border-dashed px-3 py-2.5">
          <span className="min-w-0 flex-1">
            <span className="font-semibold">{sugerida.organo}</span>{" "}
            {sugerida.importe_eur == null ? null : formatCurrency(sugerida.importe_eur)}, sin declarar
            {masSugeridas > 0 ? ` y ${masSugeridas} más` : null}
          </span>
          {cambiar ? (
            <button type="button" className={cn(ENLACE, "cursor-pointer font-medium")} onClick={cambiar}>
              Añadir
            </button>
          ) : null}
        </p>
      ) : null}
      {referencias.length ? (
        <ul className="text-tf-body space-y-3">
          {referencias.slice(0, A_LA_VISTA).map((referencia, i) => (
            <li key={`${referencia.expediente_id ?? referencia.organo}-${referencia.anio}-${i}`} className="space-y-1">
              <p className="flex justify-between gap-4">
                <span className="min-w-0 truncate">
                  {[referencia.organo, nombreTecnologia(referencia.tecnologia)].filter(Boolean).join(", ")}
                </span>
                <span className="tf-tnum flex-none">
                  {referencia.importe_eur == null ? "sin importe" : formatCurrency(referencia.importe_eur)}
                </span>
              </p>
              <span
                aria-hidden="true"
                ref={medidas({ width: `${((referencia.importe_eur ?? 0) / tope) * 100}%` })}
                className="bg-estrato-4 dark:bg-primary block h-2.5 min-w-1 rounded-sm"
              />
            </li>
          ))}
          {referencias.length > A_LA_VISTA ? (
            <li className="text-muted-foreground">y {referencias.length - A_LA_VISTA} más</li>
          ) : null}
        </ul>
      ) : sugerida ? null : (
        <Vacio>Trabajos parecidos que ya hayas hecho: es lo primero que mira un pliego para fiarse de ti.</Vacio>
      )}
    </Bloque>
  );
}

const FIGURAS = 5;

function Gente({ capacidad, onCambiar }: Props) {
  const perfiles = capacidad.perfiles_equipo ?? [];
  const personas = perfiles.reduce((suma, { cantidad }) => suma + cantidad, 0);
  const cambiar = onCambiar ? () => onCambiar("perfiles_equipo") : undefined;
  if (!perfiles.length)
    return (
      <Bloque titulo="La gente que acreditas" accion="Poner los perfiles" onCambiar={cambiar}>
        <Vacio>Qué perfiles tienes en plantilla y con cuántos años de experiencia: muchos pliegos lo piden.</Vacio>
      </Bloque>
    );
  return (
    <Bloque
      titulo={personas === 1 ? "1 persona acreditada" : `${formatNumber(personas)} personas acreditadas`}
      accion="Cambiar los perfiles"
      onCambiar={cambiar}
    >
      <ul className="text-tf-body space-y-4">
        {perfiles.map(({ rol, anios, cantidad }, i) => (
          <li key={`${rol}-${i}`} className="grid grid-cols-[6.5rem_minmax(0,1fr)] items-center gap-3">
            <svg
              viewBox="0 0 105 30"
              aria-hidden="true"
              className="fill-estrato-5 dark:fill-primary h-[30px] w-[105px]"
            >
              {Array.from({ length: Math.min(cantidad, FIGURAS) }, (_, n) => (
                <g key={n} transform={`translate(${n * 21} 0)`}>
                  <circle cx={8} cy={5} r={5} />
                  <path d="M0 30V20q0-8 8-8t8 8v10z" />
                </g>
              ))}
            </svg>
            <span className="min-w-0">
              <span className="block font-medium text-pretty">{rol}</span>
              <span className="text-muted-foreground tf-tnum">
                {cantidad === 1 ? "1 persona" : `${formatNumber(cantidad)} personas`}
                {anios ? `, ${anios === 1 ? "1 año" : `${formatNumber(anios)} años`} de experiencia` : null}
              </span>
            </span>
          </li>
        ))}
      </ul>
    </Bloque>
  );
}

function Vacio({ children }: { children: React.ReactNode }) {
  return <p className="text-tf-body text-muted-foreground max-w-prose text-pretty">{children}</p>;
}
