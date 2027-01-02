"use client";

import * as React from "react";
import { PanelError, PanelLoading, SectionTitle } from "@/components/console/panel";
import { PuntuacionesActa } from "@/components/pursuits/puntuaciones-acta";
import { useLicitadores } from "@/hooks/use-licitacion";
import type { LicitacionDetail } from "@/lib/licitacion-detail";

/**
 * Quién se presentó a una licitación ya adjudicada y quién perdió (CU-63), la
 * siga alguien o no.
 *
 * No sale si no hay a quién nombrar: sin adjudicar, o con una sola oferta, que
 * es la del adjudicatario que ya se ve encima.
 */
export function FichaLicitadores({ licitacion: l }: { licitacion: LicitacionDetail }) {
  const conRivales = (l.adjudicatarios ?? []).some((a) => a.n_ofertas_recibidas !== 1);
  return conRivales ? <Bloque licitacionId={l.id_externo} /> : null;
}

function Bloque({ licitacionId }: { licitacionId: string }) {
  const id = React.useId();
  const { data, isPending, error, refetch } = useLicitadores(licitacionId);
  return (
    <section aria-labelledby={id}>
      <SectionTitle as="h3" id={id}>
        Quién se presentó
      </SectionTitle>
      {data ? (
        <PuntuacionesActa key={licitacionId} licitacionId={licitacionId} puntuaciones={data} />
      ) : isPending ? (
        <PanelLoading height={96} />
      ) : (
        <PanelError
          variant="inline"
          title="No se pudo cargar quién se presentó"
          error={error}
          onRetry={() => void refetch()}
        />
      )}
    </section>
  );
}
