"use client";

/**
 * «¿Cumples lo que piden?» en la ficha del expediente, antes de abrir la
 * oportunidad.
 *
 * Es el checklist de la oportunidad (`ChecklistGoNoGo`) contra
 * `GET /licitaciones/{id}/checklist`. Aquí va la respuesta: los conteos, que
 * vienen de la API (ADR-014), y lo que **no** se cumple con su porqué. El
 * veredicto de cada requisito lo lleva su propia fila en Requisitos, justo
 * debajo, con lo que pide y la página del pliego que lo dice.
 *
 * Si algo queda sin contrastar por falta de tu dato se dice una vez, con dónde
 * completarlo: casi toda organización nueva llega sin capacidad declarada.
 *
 * Cuando algo no se cumple, debajo van los socios con los que ir en UTE en el
 * segmento (`SociosUte`): un «no» con quién convertirlo en un «sí».
 */

import * as React from "react";
import { BarraTramos } from "@/components/console/dibujos";
import { EnlaceIr, PanelError, PanelLoading, PanelTitle } from "@/components/console/panel";
import { SociosUte } from "@/components/competitors/socios-ute";
import { faltaDatoPropio, motivoDeItem, veredictoDeItem } from "@/components/pursuits/checklist-familia";
import { useChecklistLicitacion } from "@/hooks/use-licitacion";
import type { LicitacionDetail } from "@/lib/licitacion-detail";

const COMPLETAR_CAPACIDAD = "/equipo?tab=organizacion#capacidad";

function Cifra({ children }: { children: React.ReactNode }) {
  return <span className="tf-tnum text-foreground font-medium">{children}</span>;
}

export function FichaCumplo({ licitacion: l }: { licitacion: LicitacionDetail }) {
  const id = React.useId();
  const { data, isPending, error, refetch } = useChecklistLicitacion(l.id_externo);
  const titulo = <PanelTitle as="h3" id={id} title="¿Cumples lo que piden?" />;

  if (isPending) {
    return (
      <section aria-labelledby={id}>
        {titulo}
        <PanelLoading height={84} />
      </section>
    );
  }
  if (error || !data) {
    return (
      <section aria-labelledby={id}>
        {titulo}
        <PanelError
          variant="inline"
          title="No se pudo contrastar el expediente con tu capacidad"
          error={error}
          onRetry={() => void refetch()}
        />
      </section>
    );
  }

  const conHechos = (data.familias ?? []).filter((familia) => !familia.sin_hechos);
  const items = conHechos.flatMap((familia) => familia.items ?? []);
  const sinTuDato = conHechos
    .filter((familia) => (familia.items ?? []).some(faltaDatoPropio))
    .map((familia) => familia.etiqueta.toLowerCase());
  const incumplidos = items.filter((item) => veredictoDeItem(item) === "no_cumple");
  const hayFuente = data.ficha_estado != null || data.usa_condiciones_oficiales === true;
  const total = data.requisitos_extraidos;
  const sinContrastar = data.desconocido_extraidos;

  if (!hayFuente || total === 0) {
    return (
      <section aria-labelledby={id}>
        {titulo}
        <p className="text-tf-body text-muted-foreground text-pretty">
          Todavía no hay requisitos con los que comparar: salen de la solvencia del anuncio y de lo que se extrae del
          pliego.
        </p>
      </section>
    );
  }

  const contrastado = data.cumple + data.no_cumple > 0;
  const parte = (n: number) => (n / total) * 100;
  return (
    <section aria-labelledby={id}>
      {titulo}
      {contrastado && (
        <BarraTramos
          className="mb-2.5 h-2.5"
          tramos={[
            { clave: "cumple", pct: parte(data.cumple), color: "hsl(var(--success))" },
            { clave: "no_cumple", pct: parte(data.no_cumple), color: "hsl(var(--destructive))" },
          ]}
        />
      )}
      <p role="status" className="text-tf-body leading-relaxed text-pretty">
        {!contrastado ? (
          total === 1 ? (
            "Todavía no se puede contrastar el requisito."
          ) : (
            <>
              Todavía no se puede contrastar ninguno de los <Cifra>{total}</Cifra> requisitos.
            </>
          )
        ) : (
          <>
            De <Cifra>{total}</Cifra> {total === 1 ? "requisito" : "requisitos"}, cumples <Cifra>{data.cumple}</Cifra> y
            no cumples <Cifra>{data.no_cumple}</Cifra>
            {sinContrastar > 0 ? (
              <>
                ; <Cifra>{sinContrastar}</Cifra> {sinContrastar === 1 ? "queda" : "quedan"} sin contrastar
              </>
            ) : null}
            .
          </>
        )}
      </p>
      {sinContrastar > 0 ? (
        <div className="text-muted-foreground text-tf-meta mt-1 leading-relaxed text-pretty">
          <p>
            Sin contrastar es una pregunta abierta, no un no.
            {sinTuDato.length > 0 ? ` Falta tu dato en ${new Intl.ListFormat("es").format(sinTuDato)}.` : null}
          </p>
          {sinTuDato.length > 0 ? (
            <EnlaceIr href={COMPLETAR_CAPACIDAD} className="mt-1.5">
              Completar la capacidad de tu organización
            </EnlaceIr>
          ) : null}
        </div>
      ) : null}

      {data.no_cumple > 0 ? (
        <>
          <ul className="divide-divider border-divider mt-3 divide-y border-t">
            {incumplidos.map((item, i) => (
              <li key={`${item.requisito}-${i}`} className="py-2">
                <p className="text-tf-body line-clamp-3 font-medium">{item.requisito}</p>
                <p className="text-tf-meta text-muted-foreground">{motivoDeItem(item)}</p>
              </li>
            ))}
          </ul>
          <div className="border-divider border-t pt-3">
            <p className="text-muted-foreground text-tf-meta mb-2 leading-relaxed">
              Estas empresas ganan en este segmento y suelen ir en UTE: con una de ellas podrías cubrir lo que te falta.
            </p>
            <SociosUte cpv={l.cpv} ccaa={l.ccaa} />
          </div>
        </>
      ) : null}
    </section>
  );
}
