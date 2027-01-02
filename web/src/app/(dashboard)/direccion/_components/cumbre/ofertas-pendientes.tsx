"use client";

/**
 * «¿Cuáles ganas?»: las ofertas presentadas sin resultado, para probar en qué
 * acabaría el año. Es una suposición de quien mira y no se guarda.
 *
 * En escritorio cada una es un bloque del tamaño de su importe, a la derecha de
 * hoy y encima de lo ganado; las marcadas bajan a apilarse primero. En móvil
 * los bloques son solo el dibujo (`BloquesOfertas`) y se marcan en una lista.
 */
import Link from "next/link";
import { Check } from "lucide-react";

import { enlaceTablero } from "@/app/(dashboard)/oportunidades/_lib/filtros-tablero";
import { medidas } from "@/lib/medidas";
import { cn, formatNumber } from "@/lib/utils";
import { dinero, preguntaOfertas, sinOfertasQueDibujar, type Montana, type Oferta } from "../../_lib/cumbre";
import { nombreDe, px } from "./montana";

interface Supuesto {
  montana: Montana;
  /** La montaña aún se mueve: van pegadas a su cima, sin la transición de cuando se marca una. */
  creciendo: boolean;
  elegidas: ReadonlySet<number>;
}

/** Las marcadas primero, y dentro de cada grupo la mayor debajo: su altura desde el suelo. */
function apilar({ montana, elegidas }: Pick<Supuesto, "montana" | "elegidas">) {
  const orden = [...montana.ofertas].sort(
    (a, b) => Number(elegidas.has(b.pursuit_id)) - Number(elegidas.has(a.pursuit_id)),
  );
  const suelos = new Map<number, number>();
  let suelo = montana.altoGanado;
  for (const oferta of orden) {
    suelos.set(oferta.pursuit_id, suelo);
    suelo += oferta.importe_eur * montana.escala;
  }
  return suelos;
}

const MARCADA = "bg-cumbre-cima text-rail";
const SIN_MARCAR = "bg-cumbre-oferta text-foreground";

export function BloquesOfertas(supuesto: Supuesto) {
  const suelos = apilar(supuesto);
  return (
    <div aria-hidden="true" className="lg:hidden">
      {supuesto.montana.ofertas.map((oferta) => (
        <span
          key={oferta.pursuit_id}
          className={cn(
            "absolute right-0 bottom-0 left-(--hoy) translate-y-(--subida)",
            !supuesto.creciendo && "transition-[translate,background-color] duration-200",
            supuesto.elegidas.has(oferta.pursuit_id) ? MARCADA : SIN_MARCAR,
          )}
          ref={medidas({
            "--subida": `calc(-1 * ${px(suelos.get(oferta.pursuit_id) ?? 0)})`,
            height: `calc(${px(oferta.importe_eur * supuesto.montana.escala)} - 2px)`,
          })}
        />
      ))}
    </div>
  );
}

const aOportunidades = (texto: string, filtros: Parameters<typeof enlaceTablero>[0] = {}) => (
  <>
    <Link href={enlaceTablero(filtros)} className="hover:text-foreground underline underline-offset-2">
      {texto}
    </Link>
    {". "}
  </>
);

/** Las que no se dibujan: las pequeñas, las que no tienen importe y las que se sabrán el año que viene. */
function Resto({
  montana,
  despues,
  sinImporte,
  anio,
}: Pick<Pendientes, "montana" | "despues" | "sinImporte" | "anio">) {
  const { n, importe } = montana.resto;
  if (n === 0 && despues === 0 && sinImporte === 0) return null;
  const les = sinImporte === 1 ? "le" : "les";
  return (
    <p className="text-tf-meta text-muted-foreground mt-1">
      {n > 0 ? aOportunidades(`Y ${formatNumber(n)} más, ${dinero(importe)}`) : null}
      {sinImporte > 0
        ? aOportunidades(
            n + montana.ofertas.length > 0
              ? `A ${formatNumber(sinImporte)} más ${les} falta el importe`
              : `Pon${les} el importe`,
            { importe: "presentadas_sin_importe" },
          )
        : null}
      {despues > 0 ? `${formatNumber(despues)} se ${despues === 1 ? "sabrá" : "sabrán"} en ${anio + 1}.` : null}
    </p>
  );
}

interface Pendientes extends Supuesto {
  ganado: number;
  objetivo: number | null;
  anio: number;
  /** Presentadas cuyo resultado se espera para el año que viene. */
  despues: number;
  /** Presentadas que no se pueden dibujar porque no tienen importe. */
  sinImporte: number;
  onAlternar: (oferta: Oferta) => void;
}

export function OfertasPendientes({
  montana,
  creciendo,
  elegidas,
  ganado,
  objetivo,
  anio,
  despues,
  sinImporte,
  onAlternar,
}: Pendientes) {
  const suelos = apilar({ montana, elegidas });
  const marcadas = montana.ofertas.filter((oferta) => elegidas.has(oferta.pursuit_id));
  const total = montana.ofertas.reduce(
    (suma, oferta) => ({ n: suma.n + oferta.n, importe: suma.importe + oferta.importe_eur }),
    montana.resto,
  );
  return (
    <section
      aria-label="Ofertas sin resultado"
      className="max-lg:bg-cumbre-meses px-4 pt-4 pb-5 lg:pointer-events-none lg:absolute lg:top-3 lg:right-0 lg:bottom-9 lg:left-(--hoy) lg:p-0"
    >
      <div className="lg:pr-6 lg:pl-4">
        <p aria-live="polite" className="font-display text-tf-title min-h-12 font-semibold text-balance">
          {total.n > 0 ? preguntaOfertas(total, ganado, objetivo, marcadas) : sinOfertasQueDibujar(sinImporte)}
        </p>
        <div className="lg:pointer-events-auto">
          <Resto montana={montana} despues={despues} sinImporte={sinImporte} anio={anio} />
        </div>
      </div>
      <ul className="max-lg:mt-3 max-lg:space-y-1.5 lg:absolute lg:inset-x-0 lg:bottom-0">
        {montana.ofertas.map((oferta) => {
          const marcada = elegidas.has(oferta.pursuit_id);
          return (
            <li
              key={oferta.pursuit_id}
              className={cn(
                "lg:pointer-events-auto lg:absolute lg:inset-x-0 lg:bottom-0 lg:h-(--alto) lg:translate-y-(--subida)",
                !creciendo && "transition-transform duration-200",
              )}
              ref={medidas({
                "--subida": `${-(suelos.get(oferta.pursuit_id) ?? 0)}px`,
                "--alto": `${oferta.importe_eur * montana.escala - 2}px`,
              })}
            >
              <button
                type="button"
                aria-pressed={marcada}
                // Empieza por lo que se ve, como los estratos de `montana.tsx`.
                aria-label={`${nombreDe(oferta)} ${dinero(oferta.importe_eur)}: ¿y si la ganas?`}
                onClick={() => onAlternar(oferta)}
                className={cn(
                  "text-tf-body @container flex w-full items-center gap-2 px-3.5 text-left hover:brightness-110 focus-visible:relative focus-visible:z-10 max-lg:h-12 max-lg:rounded-md lg:h-full",
                  marcada ? MARCADA : SIN_MARCAR,
                )}
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    "grid size-5 flex-none place-items-center rounded-sm lg:size-4",
                    marcada ? "bg-rail text-cumbre-cima" : "border-muted-foreground border-2 lg:border",
                  )}
                >
                  {marcada ? <Check className="size-3.5" strokeWidth={3} /> : null}
                </span>
                <span className="min-w-0 flex-1 truncate font-semibold">{nombreDe(oferta)}</span>{" "}
                <span className="tf-tnum hidden flex-none @min-[15rem]:inline">{dinero(oferta.importe_eur)}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
