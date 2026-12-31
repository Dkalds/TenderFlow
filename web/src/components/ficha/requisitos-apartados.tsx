"use client";

import * as React from "react";
import { SectionTitle } from "@/components/console/panel";
import { CRITERIOS, porAmbito, type Apartado } from "@/components/ficha/requisitos-datos";
import {
  FilaRequisito,
  ListaCriterios,
  ListaRecortada,
  RotuloDeLista,
  type ContextoDeFila,
} from "@/components/ficha/requisitos-filas";
import type { Requisito } from "@/components/ficha/requisitos-tipos";
import type { useLecturaDelPliego } from "@/components/ficha/use-lectura-del-pliego";
import { EnlaceAlPliego } from "@/components/pliego/enlace-al-pliego";
import { Skeleton } from "@/components/ui/skeleton";
import type { CondicionesAmbito } from "@/hooks/use-condiciones-oficiales";

/** Los apartados de Requisitos: un título, de quién es lo que lista, y sus filas. */

/** Lo que cabe de cada lista antes de «Ver más». */
const FILAS_VISIBLES = 3;

const ORIGEN_ANUNCIO = "Del anuncio";

export interface FuentesLeidas {
  /** `null` si no se pudo leer el anuncio: entonces no se afirma que falte. */
  ambitos: readonly CondicionesAmbito[] | null;
  pliego: ReturnType<typeof useLecturaDelPliego>;
  licitacionId: string;
}

export function Seccion({ titulo, origen, children }: { titulo: string; origen?: string; children: React.ReactNode }) {
  const id = React.useId();
  return (
    <section aria-labelledby={id}>
      <SectionTitle as="h4" id={id} hint={origen} className="mb-1">
        {titulo}
      </SectionTitle>
      {children}
    </section>
  );
}

/** Un apartado que siempre sale y del que no hay nada: qué falta, y el pliego a mano. */
export function Falta({ pliego, licitacionId }: Omit<FuentesLeidas, "ambitos">) {
  if (pliego.isPending) return <Skeleton className="h-5 w-2/3" />;
  return (
    <p className="text-tf-body text-muted-foreground text-pretty">
      {pliego.falta} <EnlaceAlPliego licitacionId={licitacionId} />
    </p>
  );
}

export function ListaDeFilas({ items, ...fila }: { items: readonly Requisito[] } & ContextoDeFila) {
  return (
    <ListaRecortada items={items} n={FILAS_VISIBLES} className="divide-divider divide-y">
      {(requisito, i) => <FilaRequisito key={`${requisito.titulo}-${i}`} requisito={requisito} {...fila} />}
    </ListaRecortada>
  );
}

/** Con una sola fuente lo dice el título del apartado; con las dos, cada lista. */
export function ListaDeRequisitos({
  apartado,
  ambitos,
  pliego,
  licitacionId,
  ...fila
}: { apartado: Apartado } & FuentesLeidas & ContextoDeFila) {
  const anuncio = apartado.delAnuncio && ambitos ? porAmbito(ambitos, apartado.delAnuncio) : [];
  const extraidos = pliego.hechos ? apartado.delPliego(pliego.hechos) : [];
  if (anuncio.length === 0 && extraidos.length === 0) {
    if (!apartado.delAnuncio || !ambitos) return null;
    return (
      <Seccion titulo={apartado.titulo}>
        <Falta pliego={pliego} licitacionId={licitacionId} />
      </Seccion>
    );
  }
  const dosFuentes = anuncio.length > 0 && extraidos.length > 0;
  return (
    <Seccion
      titulo={apartado.titulo}
      origen={dosFuentes ? undefined : anuncio.length > 0 ? ORIGEN_ANUNCIO : pliego.origen}
    >
      {anuncio.map((grupo) => (
        <React.Fragment key={grupo.rotulo ?? "expediente"}>
          {(dosFuentes || grupo.rotulo) && (
            <RotuloDeLista>{[dosFuentes && ORIGEN_ANUNCIO, grupo.rotulo].filter(Boolean).join(" · ")}</RotuloDeLista>
          )}
          <ListaDeFilas items={grupo.items} {...fila} />
        </React.Fragment>
      ))}
      {extraidos.length > 0 && (
        <>
          {dosFuentes && <RotuloDeLista>{pliego.origen}</RotuloDeLista>}
          <ListaDeFilas items={extraidos} {...fila} />
        </>
      )}
    </Seccion>
  );
}

/**
 * «Con qué se gana». Mandan los del anuncio, que son los oficiales; los del
 * pliego repiten casi siempre los mismos con su página, así que van plegados.
 */
export function Criterios({
  ambitos,
  pliego,
  licitacionId,
  ...cita
}: FuentesLeidas & Omit<ContextoDeFila, "familias">) {
  const anuncio = ambitos ? porAmbito(ambitos, CRITERIOS.delAnuncio) : [];
  const extraidos = pliego.hechos ? CRITERIOS.delPliego(pliego.hechos) : [];
  if (anuncio.length === 0) {
    return (
      <Seccion titulo={CRITERIOS.titulo} origen={extraidos.length > 0 ? pliego.origen : undefined}>
        {extraidos.length > 0 ? (
          <ListaCriterios criterios={extraidos} {...cita} />
        ) : (
          <Falta pliego={pliego} licitacionId={licitacionId} />
        )}
      </Seccion>
    );
  }
  return (
    <Seccion titulo={CRITERIOS.titulo} origen={ORIGEN_ANUNCIO}>
      {anuncio.map((grupo) => (
        <React.Fragment key={grupo.rotulo ?? "expediente"}>
          {grupo.rotulo && <RotuloDeLista>{grupo.rotulo}</RotuloDeLista>}
          <ListaCriterios criterios={grupo.items} {...cita} />
        </React.Fragment>
      ))}
      {extraidos.length > 0 && (
        <DetalleDelPliego n={extraidos.length}>
          <ListaCriterios criterios={extraidos} {...cita} />
        </DetalleDelPliego>
      )}
    </Seccion>
  );
}

/** Lo que el anuncio ya lista y el pliego repite con más detalle: a mano, sin duplicarlo a la vista. */
export function DetalleDelPliego({ n, children }: { n: number; children: React.ReactNode }) {
  return (
    <details className="mt-3">
      <summary className="text-tf-meta text-primary cursor-pointer rounded-sm font-medium">
        {n === 1 ? "El que detalla el pliego, con su página" : `Los ${n} que detalla el pliego, con su página`}
      </summary>
      <div className="mt-1.5">{children}</div>
    </details>
  );
}
