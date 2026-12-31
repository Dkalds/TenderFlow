"use client";

import * as React from "react";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { BarraPct } from "@/components/console/dibujos";
import { PanelEmpty, PanelError, PanelLoading, SectionTitle } from "@/components/console/panel";
import { useSimilares } from "@/hooks/use-licitacion";
import { estadoLabel } from "@/lib/estados";
import { formatCurrency, formatDate, formatNumber } from "@/lib/utils";

/** Cómo se ordenaron, en palabras de quien lee (`metodo` de la respuesta). */
const ORDEN: Record<string, string> = {
  fts: "palabras en común",
  embedding: "parecido de significado",
};

/** Los parecidos en neutro: el acento es para este expediente. */
const COLOR_PARECIDO = "hsl(var(--muted-foreground) / 0.55)";

/**
 * Expedientes parecidos a este, de cualquier órgano y del mismo CPV
 * (`GET /licitaciones/{id}/similares`, que existía sin consumidor).
 *
 * El predecesor que trae la misma respuesta no se repite aquí: lo enseña la
 * competencia esperada como incumbente. El pie dice cuántos candidatos se
 * evaluaron y por qué criterio se ordenaron (ADR-014): sin embeddings el orden
 * es peor, y una lista ordenada por un criterio que no se dice no se puede leer.
 */
export function FichaSimilares({
  licitacionId,
  importe,
}: {
  licitacionId: string;
  /** El importe de este expediente, para dibujar los otros a su lado. */
  importe?: number | null;
}) {
  const id = React.useId();
  const { data, isPending, error, refetch } = useSimilares(licitacionId);
  // `default_factory=list` en el DTO: el esquema la marca opcional, llega siempre.
  const similares = data?.similares ?? [];
  // La barra más larga es el importe mayor de los que se ven, este incluido.
  const tope = Math.max(0, importe ?? 0, ...similares.map((similar) => similar.importe ?? 0));

  return (
    <section aria-labelledby={id}>
      <SectionTitle as="h3" id={id}>
        Expedientes parecidos
      </SectionTitle>
      {isPending ? (
        <PanelLoading height={96} />
      ) : error || !data ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar los parecidos"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : similares.length === 0 ? (
        <PanelEmpty
          size="sm"
          title="Ningún expediente parecido"
          hint={
            data.n === 0
              ? "No hay otros expedientes del mismo CPV con los que comparar."
              : `Ninguno de los ${formatNumber(data.n)} expedientes evaluados aparece como parecido.`
          }
        />
      ) : (
        <>
          {importe != null && tope > 0 && (
            // La vara de medir va primero: las barras de debajo están a su escala.
            <div className="border-divider mb-2 border-b pb-2.5">
              <p className="tf-tnum text-tf-meta flex justify-between gap-3">
                <span className="text-muted-foreground">Este expediente</span>
                <span className="font-semibold">{formatCurrency(importe)}</span>
              </p>
              <BarraPct pct={(importe / tope) * 100} className="mt-1.5 h-1.5" />
            </div>
          )}
          <ul className="divide-divider divide-y">
            {similares.map((similar) => (
              <li key={similar.id_externo} className="py-2 first:pt-0">
                <EnlaceFicha
                  idExterno={similar.id_externo}
                  className="text-tf-body hover:text-primary font-medium text-pretty"
                >
                  {similar.titulo || similar.id_externo}
                </EnlaceFicha>
                <p className="text-muted-foreground text-tf-meta">
                  {[
                    similar.organo_contratacion,
                    similar.importe != null ? formatCurrency(similar.importe) : null,
                    similar.estado ? estadoLabel(similar.estado) : null,
                    similar.fecha_publicacion ? `publicado el ${formatDate(similar.fecha_publicacion)}` : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
                {similar.importe != null && tope > 0 && (
                  <BarraPct pct={(similar.importe / tope) * 100} color={COLOR_PARECIDO} className="mt-1.5 h-1.5" />
                )}
              </li>
            ))}
          </ul>
          <p className="text-muted-foreground text-tf-micro mt-2">
            {data.n === 1
              ? "Un solo expediente del mismo CPV evaluado."
              : `${formatNumber(data.n)} expedientes del mismo CPV evaluados, ordenados por ${ORDEN[data.metodo ?? "fts"] ?? data.metodo}.`}
          </p>
        </>
      )}
    </section>
  );
}
