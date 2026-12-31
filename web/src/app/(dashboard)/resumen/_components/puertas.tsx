"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { useScopedHref } from "@/lib/filters";
import type { Costa } from "../_hooks/use-costa";
import { FRANJA } from "../_lib/marco";

/** Cada hueco de la franja: la cifra, y a su lado lo que cuenta y a dónde lleva. */
export const PUERTA =
  "group grid min-h-18 grid-cols-[5.75rem_minmax(0,1fr)] items-center gap-x-4 py-2.5 @4xl:grid-cols-[auto_1fr]";
export const CIFRA = "font-display tf-tnum text-tf-cifra";

export function Destino({ children }: { children: ReactNode }) {
  return (
    <span className="font-display text-tf-title text-primary mt-0.5 flex items-center gap-2 font-semibold group-hover:underline @max-4xl:justify-between">
      {children}
      <ArrowRight className="h-4 w-4 flex-none" aria-hidden="true" />
    </span>
  );
}

interface Comun {
  /** Aún no se sabe si van las puertas o los primeros pasos. */
  esperar: boolean;
  onReintentar: () => void;
}

const HUECO = `${PUERTA} border-rail-line border-t first:border-t-0 @xl:nth-2:border-t-0 @4xl:border-t-0`;
const TEXTO = "text-tf-body text-rail-muted block text-balance";

function Puerta({ destino, href, puerta, falla, esperar, onReintentar }: Costa["puertas"][number] & Comun) {
  const scopedHref = useScopedHref();
  if (falla && !puerta) {
    return (
      <div className={HUECO}>
        <div className="col-span-2">
          <span className={TEXTO}>
            No se pudo cargar.{" "}
            <button
              type="button"
              onClick={onReintentar}
              className="text-foreground min-h-6 cursor-pointer underline underline-offset-4"
            >
              Reintentar<span className="sr-only"> {destino}</span>
            </button>
          </span>
          <Link href={scopedHref(href)} className="block">
            <Destino>{destino}</Destino>
          </Link>
        </div>
      </div>
    );
  }
  const cargando = esperar || !puerta;
  const cifra = cargando ? <Skeleton className="h-10 w-14" /> : puerta.numero;
  return (
    <Link href={scopedHref(puerta?.href ?? href)} className={HUECO}>
      {cifra && <span className={CIFRA}>{cifra}</span>}{" "}
      <span className={cifra ? undefined : "col-span-2"}>
        {cargando ? <Skeleton className="h-4 w-32 rounded-sm" /> : <span className={TEXTO}>{puerta.texto}</span>}{" "}
        <Destino>{destino}</Destino>
      </span>
    </Link>
  );
}

/** A dónde se sigue desde el Resumen, con la cifra que dice si merece la pena entrar. */
export function Puertas({ puertas, ...comun }: { puertas: Costa["puertas"] } & Comun) {
  return (
    <nav aria-label="Sigue en" className={`${FRANJA} @xl:grid-cols-2 @4xl:grid-cols-[repeat(4,auto)]`}>
      {puertas.map((puerta) => (
        <Puerta key={puerta.destino} {...puerta} {...comun} />
      ))}
    </nav>
  );
}
