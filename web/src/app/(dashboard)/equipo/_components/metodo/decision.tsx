"use client";

import * as React from "react";
import Link from "next/link";
import { PanelError } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import type { Schemas } from "@/lib/api-types";
import { medidas } from "@/lib/medidas";
import { cn, formatPercent } from "@/lib/utils";
import type { Metodo } from "../../_hooks/use-metodo";
import { type Decision as Decidido, decimal, escalaDe, nombresDe, partes } from "../../_lib/metodo";
import { ENLACE } from "../personas/ficha-persona";
import { MasMenos } from "./mas-menos";

/** Lo que se pregunta en cada criterio. Uno nuevo de la API sale con su etiqueta. */
const PREGUNTAS: Record<string, string> = {
  encaje: "¿Es lo tuyo?",
  capacidad: "¿Tienes gente para hacerlo?",
  competencia: "¿Puedes ganar al que está?",
  rentabilidad: "¿Compensa lo que deja?",
  riesgo: "¿Hay poco que perder?",
};

/** De lo que más pesa en la lista a lo que menos: el mismo tono en la barra y en su fila. */
const TONOS = [
  "bg-cumbre-honda text-rail-foreground",
  "bg-rio-1 text-rail-foreground",
  "bg-cumbre-media text-rail",
  "bg-estrato-3 dark:bg-orilla text-rail",
  "bg-cumbre-cima text-rail",
];
const tono = (i: number) => TONOS[i % TONOS.length];

/** Por debajo de esta parte, el nombre no cabe en su tramo de la barra. */
const CABE = 0.14;
/** Las filas que se ven sin pedir más. */
const VISIBLES = 10;
const SIN_PUNTUAR = 4;

const nombreDe = (criterio: string) => criterio.charAt(0).toUpperCase() + criterio.slice(1);

export function Decision({ metodo }: { metodo: Metodo }) {
  const decidido = metodo.decision.valor;
  if (!decidido) return <Skeleton className="h-96 w-full" />;
  return (
    <div className="grid gap-x-16 gap-y-10 xl:grid-cols-2">
      <Pesos metodo={metodo} decidido={decidido} />
      <PorDecidir metodo={metodo} decidido={decidido} />
    </div>
  );
}

function Pesos({ metodo, decidido }: { metodo: Metodo; decidido: Decidido }) {
  const { criterios, pesosGuardados, canManage, decision } = metodo;
  const { pesos } = decidido;
  const parte = partes(pesos);
  // La escala sale de lo guardado: si saliera de lo que se ensaya, cambiaría a mitad de camino.
  const { techo, paso } = escalaDe(pesosGuardados);
  const conPeso = Object.values(pesos).filter((peso) => peso > 0).length;
  return (
    <section aria-labelledby="metodo-pesos" className="min-w-0">
      <h3 id="metodo-pesos" className="font-display text-tf-title font-semibold">
        Qué pesa más al decidir
      </h3>
      <div aria-hidden="true" className="mt-4 flex h-13 gap-0.5 overflow-hidden rounded-md">
        {criterios.map(({ criterio }, i) => (
          <span
            key={criterio}
            ref={medidas({ "flex-grow": String(parte[criterio] ?? 0) })}
            className={cn(
              "text-tf-body flex min-w-0 basis-0 items-center justify-center overflow-hidden font-semibold",
              tono(i),
            )}
          >
            {(parte[criterio] ?? 0) >= CABE ? <span className="truncate px-1">{nombreDe(criterio)}</span> : null}
          </span>
        ))}
      </div>
      <ul className="mt-2">
        {criterios.map(({ criterio, etiqueta }, i) => {
          const peso = pesos[criterio] ?? 0;
          const porcentaje = (
            <span className="tf-tnum w-13 text-center font-semibold">
              {formatPercent((parte[criterio] ?? 0) * 100, 0)}
            </span>
          );
          return (
            <li
              key={criterio}
              className="text-tf-body flex items-center gap-4 border-t py-2.5 first:border-t-0 md:min-h-17"
            >
              <span className="min-w-0 flex-1 md:w-50 md:flex-none">
                <span className="block font-semibold">{nombreDe(criterio)}</span>{" "}
                <span className="text-muted-foreground">{PREGUNTAS[criterio] ?? etiqueta}</span>
              </span>
              <span aria-hidden="true" className="flex flex-1 gap-1 max-md:hidden">
                {[0, 1, 2, 3, 4].map((k) => (
                  <span
                    key={k}
                    className={cn("h-3 flex-1 rounded-sm", k < Math.ceil((peso / techo) * 5) ? tono(i) : "bg-muted")}
                  />
                ))}
              </span>
              {canManage ? (
                <MasMenos
                  nombre={nombreDe(criterio)}
                  valor={peso}
                  paso={paso}
                  max={techo}
                  // Con todos a cero no habría con qué decidir: el último que pesa se queda.
                  min={conPeso === 1 && peso > 0 ? Math.min(peso, paso) : 0}
                  onCambiar={(nuevo) => decision.cambiar({ ...decidido, pesos: { ...pesos, [criterio]: nuevo } })}
                >
                  {porcentaje}
                </MasMenos>
              ) : (
                porcentaje
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Las ofertas que esperan un sí o un no, puestas en la regla del 1 al 5 con el corte marcado. */
function PorDecidir({ metodo, decidido }: { metodo: Metodo; decidido: Decidido }) {
  const { efecto, canManage, decision } = metodo;
  const [todas, setTodas] = React.useState(false);
  const { data } = efecto;
  const puntuadas = data?.ofertas.filter(({ total }) => total != null) ?? [];
  const sinPuntuar = data?.ofertas.filter(({ total }) => total == null) ?? [];
  const n = data?.ofertas.length ?? 0;
  const nombres = nombresDe(data?.ofertas ?? []);
  const hayMas = puntuadas.length > VISIBLES || sinPuntuar.length > SIN_PUNTUAR;
  return (
    <section aria-labelledby="metodo-por-decidir" className="min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
        <h3 id="metodo-por-decidir" className="font-display text-tf-title font-semibold">
          {n === 1
            ? "Tu oferta por decidir"
            : n
              ? `Tus ${n} ofertas ${data?.truncado ? "más recientes " : ""}por decidir`
              : "Tus ofertas por decidir"}
        </h3>
        <span className="text-tf-body flex items-center gap-3">
          Corte
          {canManage ? (
            <MasMenos
              nombre="Corte"
              valor={decidido.umbral}
              paso={0.5}
              min={1}
              max={5}
              onCambiar={(umbral) => decision.cambiar({ ...decidido, umbral })}
            >
              <span className="tf-tnum w-9 text-center font-semibold">{decimal(decidido.umbral)}</span>
            </MasMenos>
          ) : (
            <strong className="tf-tnum font-semibold">{decimal(decidido.umbral)}</strong>
          )}
        </span>
      </div>
      {efecto.isError && !data ? (
        <PanelError
          variant="inline"
          title="No se pudieron puntuar tus ofertas"
          error={efecto.error}
          onRetry={() => void efecto.refetch()}
        />
      ) : !data ? (
        <Skeleton className="mt-4 h-64 w-full" />
      ) : puntuadas.length === 0 ? (
        <p className="text-tf-body text-muted-foreground mt-4 max-w-md text-pretty">
          {n
            ? "Puntúa una del 1 al 5 en su ficha y verás aquí si pasa el corte."
            : "Cuando una oferta espere tu sí o tu no, verás aquí si pasa el corte."}
        </p>
      ) : (
        <Regla ofertas={todas ? puntuadas : puntuadas.slice(0, VISIBLES)} nombres={nombres} umbral={decidido.umbral} />
      )}
      {sinPuntuar.length ? (
        <>
          <h4 className="text-tf-body mt-6 font-semibold">Sin puntuar</h4>
          <ul className="text-tf-body">
            {(todas ? sinPuntuar : sinPuntuar.slice(0, SIN_PUNTUAR)).map((oferta) => (
              <li key={oferta.pursuit_id} className="flex min-h-10 items-center border-t first:border-t-0">
                <Link
                  href={`/oportunidades/${oferta.pursuit_id}`}
                  className="truncate py-1.5 underline-offset-4 hover:underline"
                >
                  {nombres[oferta.pursuit_id]}
                </Link>
              </li>
            ))}
          </ul>
        </>
      ) : null}
      {hayMas && !todas ? (
        <button type="button" className={cn(ENLACE, "diana-tactil mt-2 cursor-pointer")} onClick={() => setTodas(true)}>
          Ver las {n}
        </button>
      ) : null}
    </section>
  );
}

/** Dónde cae una nota en la regla del 1 al 5. */
const enRegla = (nota: number) => `${((nota - 1) / 4) * 100}% 0`;
const MOVIL = "absolute inset-0 transition-[translate] duration-200 motion-reduce:transition-none";

function Regla({
  ofertas,
  nombres,
  umbral,
}: {
  ofertas: Schemas["OfertaEfecto"][];
  nombres: Record<number, string>;
  umbral: number;
}) {
  return (
    <div className="relative mt-4 pt-8 pr-5">
      <div aria-hidden="true" className="pointer-events-none absolute top-0 right-5 bottom-6 left-32 md:left-48">
        <span className={cn("border-sol border-l-3", MOVIL)} ref={medidas({ translate: enRegla(umbral) })}>
          <strong className="bg-sol text-sol-foreground text-tf-body tf-tnum absolute top-0 left-0 grid h-6 min-w-6 -translate-x-3.5 place-items-center rounded-sm px-1.5 font-semibold">
            {decimal(umbral)}
          </strong>
        </span>
      </div>
      <ul>
        {ofertas.map(({ pursuit_id, titulo, total, pasa }) => (
          <li key={pursuit_id} className="text-tf-body flex h-10 items-center">
            <Link
              href={`/oportunidades/${pursuit_id}`}
              title={titulo}
              className={cn(
                "w-32 flex-none truncate pr-3 underline-offset-4 hover:underline md:w-48",
                pasa ? "font-semibold" : "text-muted-foreground",
              )}
            >
              {nombres[pursuit_id]}
            </Link>
            <span className="before:bg-border relative h-full flex-1 before:absolute before:inset-x-0 before:top-1/2 before:h-px">
              <span className={MOVIL} ref={medidas({ translate: enRegla(total ?? 1) })}>
                <span
                  className={cn(
                    "tf-tnum absolute top-1/2 left-0 grid h-6.5 w-10 -translate-1/2 place-items-center rounded-full font-semibold",
                    pasa
                      ? "bg-primary text-primary-foreground"
                      : "bg-background text-muted-foreground border-muted-foreground border-2",
                  )}
                >
                  {decimal(total ?? 0)}
                </span>
              </span>
              <span className="sr-only">{pasa ? "Pasa el corte" : "No llega al corte"}</span>
            </span>
          </li>
        ))}
      </ul>
      <div aria-hidden="true" className="text-tf-body text-muted-foreground tf-tnum flex h-6 pl-32 md:pl-48">
        <span className="relative flex-1">
          {[1, 2, 3, 4, 5].map((nota) => (
            <span key={nota} className="absolute inset-x-0" ref={medidas({ translate: enRegla(nota) })}>
              <span className="absolute left-0 -translate-x-1/2">{nota}</span>
            </span>
          ))}
        </span>
      </div>
    </div>
  );
}
