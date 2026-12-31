"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { CotaScore } from "@/components/console/chip-banda";
import { statusLabel } from "@/components/pursuits/pursuit-presenters";
import { useScopedHref } from "@/lib/filters";
import { cn, formatCurrency, formatDia } from "@/lib/utils";
import type { Cierre } from "../_lib/cierres";
import { cuandoCierra } from "./marca";

const DESTINO = { tuya: "Oportunidades", parati: "Radar", otra: "Licitaciones" } as const;

/** El pie de la ficha: a dónde se va desde aquí. */
export function EnlaceFicha({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link
      href={href}
      className="border-divider text-primary hover:text-foreground text-tf-body mt-3.5 flex min-h-12 items-center justify-between gap-3 border-t font-semibold transition-colors"
    >
      {children}
      <ArrowRight className="h-4 w-4 flex-none" aria-hidden="true" />
    </Link>
  );
}

function Dato({ rotulo, children }: { rotulo: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-muted-foreground">{rotulo}</dt>
      <dd className="tf-tnum font-semibold">{children}</dd>
    </div>
  );
}

/** La marca del mapa, para reconocerla en la ficha. */
function Sello({ clase, dias, score, banda }: Cierre) {
  if (clase === "parati") return <CotaScore score={score} banda={banda} className="h-8" />;
  return (
    <span
      aria-hidden="true"
      className={cn(
        "size-3.5 flex-none rounded-full border",
        clase === "otra"
          ? "bg-primary border-transparent"
          : dias === 0
            ? "border-foreground bg-sol"
            : "border-foreground bg-card border-3",
      )}
    />
  );
}

/** Una licitación elegida en el mapa. */
export function FichaLicitacion({ cierre }: { cierre: Cierre }) {
  const scopedHref = useScopedHref();
  const { clase, dias, titulo, organo, ccaa, importe, fase, score, banda, publicada, href } = cierre;
  return (
    <>
      <div className="flex min-h-6 items-center gap-2">
        <Sello {...cierre} />
        <p className="text-tf-body font-semibold">
          {cuandoCierra(cierre)}
          {dias > 1 && !cierre.hora && `, en ${dias} días`}
          {dias === 1 && !cierre.hora && ", mañana"}
        </p>
      </div>
      <h2 className="font-display text-tf-title mt-2 line-clamp-3 font-semibold text-balance break-words">{titulo}</h2>
      <p className="text-tf-body text-muted-foreground mt-1.5 line-clamp-2 break-words">
        {organo}
        {ccaa && !organo.includes(ccaa) && `, ${ccaa}`}
      </p>
      <dl className="text-tf-body mt-4 flex gap-7">
        <Dato rotulo="Importe">{importe == null ? "Sin publicar" : formatCurrency(importe)}</Dato>
        {fase && <Dato rotulo="Fase">{statusLabel(fase)}</Dato>}
        {score != null && (
          <Dato rotulo="Score">
            {Math.round(score)} de 100{banda && `, ${banda.toLowerCase()}`}
          </Dato>
        )}
        {publicada && (
          <Dato rotulo="Publicada">{formatDia(publicada.slice(0, 10), { day: "numeric", month: "short" })}</Dato>
        )}
      </dl>
      <EnlaceFicha href={scopedHref(href)}>Abrir en {DESTINO[clase]}</EnlaceFicha>
    </>
  );
}
