"use client";

import * as React from "react";
import { PanelEmpty, SectionTitle } from "@/components/console/panel";
import type { Adjudicatario, LoteSinAdjudicar } from "@/lib/api-types";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { formatCurrency, formatFechaExpediente, formatNumber } from "@/lib/utils";

/** Estados en los que un expediente ya tiene desenlace: adjudicada y resuelta. */
const ESTADOS_CON_ADJUDICACION = new Set(["ADJ", "RES"]);

const DESENLACE: Readonly<Record<LoteSinAdjudicar["motivo"], string>> = {
  desierto: "Desierto",
  desistimiento: "El órgano desistió",
  renuncia: "El órgano renunció a contratar",
  sin_adjudicar: "Sin adjudicar",
};

/**
 * Quién ganó el expediente, por cuánto y contra cuántos —lote a lote cuando lo
 * hay—, tal como lo publicó la fuente (`adjudicatarios` de la ficha). Detrás, lo
 * que no ganó nadie (`sin_adjudicar`): un expediente puede tener de los dos.
 *
 * Lo que la fuente no publicó se dice («importe no publicado»): un cero o una
 * raya se leerían como dato. Un expediente abierto no pinta nada, porque no
 * tener adjudicatario es lo normal; uno adjudicado sin adjudicatario publicado
 * sí lo dice, porque es un hueco de la fuente que quien mira tiene que saber.
 */
export function FichaAdjudicatarios({ licitacion: l }: { licitacion: LicitacionDetail }) {
  const id = React.useId();
  const adjudicatarios = l.adjudicatarios ?? [];
  const sinAdjudicar = l.sin_adjudicar ?? [];
  const sinResultado = adjudicatarios.length + sinAdjudicar.length === 0;
  const adjudicada = ESTADOS_CON_ADJUDICACION.has((l.estado ?? "").trim());
  if (sinResultado && !adjudicada) return null;

  return (
    <section aria-labelledby={id}>
      <SectionTitle as="h3" id={id}>
        Adjudicación
      </SectionTitle>
      {sinResultado ? (
        <PanelEmpty
          size="sm"
          title="La fuente no ha publicado el adjudicatario"
          hint="El expediente consta como adjudicado, pero el anuncio no dice a quién."
        />
      ) : (
        <ul className="divide-divider divide-y">
          {adjudicatarios.map((adjudicatario, indice) => (
            <li
              key={`${adjudicatario.lote_numero ?? "exp"}-${adjudicatario.nif ?? adjudicatario.nombre}-${indice}`}
              className="py-2 first:pt-0 last:pb-0"
            >
              <p className="text-tf-body flex flex-wrap items-baseline gap-x-2 font-medium">
                <span>{adjudicatario.nombre}</span>
                {adjudicatario.nif && (
                  <span className="text-muted-foreground text-tf-meta font-mono">{adjudicatario.nif}</span>
                )}
              </p>
              <p className="text-muted-foreground text-tf-meta">{detalle(adjudicatario)}</p>
            </li>
          ))}
          {sinAdjudicar.map((lote) => (
            <li key={`sin-${lote.lote_numero ?? "exp"}`} className="py-2 first:pt-0 last:pb-0">
              <p className="text-tf-body font-medium">{DESENLACE[lote.motivo]}</p>
              <p className="text-muted-foreground text-tf-meta">
                {[
                  lote.lote_numero && `Lote ${lote.lote_numero}`,
                  ofertas(lote.n_ofertas_recibidas),
                  // En TED es la fecha del aviso y en PSCP la de publicación, no la de la resolución.
                  lote.fecha && `con fecha ${formatFechaExpediente(lote.fecha)}`,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

const ofertas = (n: number | null | undefined): string =>
  n != null ? `${formatNumber(n)} ${n === 1 ? "oferta" : "ofertas"}` : "ofertas no publicadas";

/** «Lote 1 · Mantenimiento · 80.000 € · 3 ofertas · el 1 oct 2026», sin inventar huecos. */
function detalle(a: Adjudicatario): string {
  const partes: string[] = [];
  if (a.lote_numero) partes.push(a.lote_titulo ? `Lote ${a.lote_numero} · ${a.lote_titulo}` : `Lote ${a.lote_numero}`);
  partes.push(a.importe_adjudicado != null ? formatCurrency(a.importe_adjudicado) : "importe no publicado");
  partes.push(ofertas(a.n_ofertas_recibidas));
  if (a.fecha_adjudicacion) partes.push(`adjudicado el ${formatFechaExpediente(a.fecha_adjudicacion)}`);
  return partes.join(" · ");
}
