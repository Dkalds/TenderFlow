"use client";

import * as React from "react";
import { PanelEmpty, SectionTitle, StatCell, StatStrip } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { cn, EMPTY, formatCurrency, formatFechaExpediente, formatNumber, formatPercent } from "@/lib/utils";

import { PAPEL, Seccion } from "@/app/(dashboard)/competencia/_components/competidores/piezas";

import { lecturaActas, type CompanyActaScores } from "./company-profile-types";

/**
 * Una media del acta: la cifra solo si hay actas bastantes; si no, cuántas hay.
 * Pistas cortas a propósito: en móvil la celda va a media anchura y se truncan.
 */
function MediaActa({ label, criterio }: { label: string; criterio: CompanyActaScores["precio"] }) {
  const actas = `${formatNumber(criterio.actas)} ${criterio.actas === 1 ? "acta" : "actas"}`;
  return criterio.pct_medio == null ? (
    <StatCell label={label} value={EMPTY} hint={`Solo ${actas}`} />
  ) : (
    <StatCell label={label} value={formatPercent(criterio.pct_medio, 0)} hint={`Media de ${actas}`} />
  );
}

type Perdida = NonNullable<CompanyActaScores["ultimas_perdidas"]>[number];

/** «Ganó Alfa SL por 52.406 € · ofertó 61.000 €», sin inventar lo que el acta no dice. */
function comoPerdio(p: Perdida): string {
  const importe = p.importe_adjudicado != null ? ` por ${formatCurrency(p.importe_adjudicado)}` : "";
  const partes = [`${p.ganadoras.length > 1 ? "Ganaron" : "Ganó"} ${p.ganadoras.join(", ")}${importe}`];
  if (p.excluida) partes.push("quedó excluida");
  else if (p.oferta != null) partes.push(`ofertó ${formatCurrency(p.oferta)}`);
  return partes.join(" · ");
}

function UltimasPerdidas({ perdidas }: { perdidas: Perdida[] }) {
  const id = React.useId();
  return (
    <section aria-labelledby={id} className="mt-5">
      <SectionTitle as="h4" id={id}>
        Últimas que perdió
      </SectionTitle>
      <ul className="divide-divider divide-y">
        {perdidas.map((p) => (
          <li key={`${p.licitacion_id}-${p.lote_numero ?? ""}`} className="py-2 first:pt-0 last:pb-0">
            <EnlaceFicha
              idExterno={p.licitacion_id}
              className="text-tf-body decoration-muted-foreground/60 hover:decoration-foreground font-medium underline underline-offset-4"
            >
              {p.titulo ?? p.licitacion_id}
              {p.lote_numero ? ` · Lote ${p.lote_numero}` : ""}
            </EnlaceFicha>
            <p className="text-tf-meta">{comoPerdio(p)}</p>
            <p className="text-tf-meta text-muted-foreground">
              {[p.organo, p.fecha_adjudicacion && formatFechaExpediente(p.fecha_adjudicacion)]
                .filter(Boolean)
                .join(" · ")}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * Dónde puntúa según las actas de la mesa, y qué ha perdido. Va aparte de los
 * cortes porque no sigue el periodo ni los filtros: no todas las plataformas
 * publican sus actas, y partir las leídas dejaría cada media por debajo del
 * mínimo.
 */
export function CompanyActas({ acta }: { acta: CompanyActaScores | null | undefined }) {
  const lectura = acta ? lecturaActas(acta) : null;
  return (
    <Seccion titulo="Cómo la puntúan">
      <div className={cn(PAPEL, "px-5 py-4")}>
        {acta ? (
          <>
            <StatStrip columns={3} sinMarco>
              <MediaActa label="Puntos de precio" criterio={acta.precio} />
              <MediaActa label="Puntos técnicos" criterio={acta.tecnica} />
              <StatCell
                label="Actas en que figura"
                value={formatNumber(acta.actas)}
                hint={acta.excluida ? `Excluida en ${formatNumber(acta.excluida)}` : "Nunca excluida"}
              />
            </StatStrip>
            {lectura ? <p className="mt-3">{lectura}</p> : null}
            <p className="text-tf-meta text-muted-foreground mt-2">
              Parte de los puntos posibles que saca, de media por acta, en las actas de la mesa ya leídas. No sigue los
              filtros del periodo, y con menos de {acta.min_actas} actas no hay media.
            </p>
            {acta.ultimas_perdidas?.length ? <UltimasPerdidas perdidas={acta.ultimas_perdidas} /> : null}
          </>
        ) : (
          <PanelEmpty
            size="sm"
            title="Todavía no hemos leído ningún acta con sus notas"
            hint="Cuando un organismo publique la puntuación técnica y la económica, aquí verás en qué parte gana y en cuál pierde."
          />
        )}
      </div>
    </Seccion>
  );
}
