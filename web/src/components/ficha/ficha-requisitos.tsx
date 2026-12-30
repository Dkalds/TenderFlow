"use client";

import * as React from "react";
import { PanelError, SectionTitle } from "@/components/console/panel";
import { CondicionesOficialesBloque } from "@/components/pliego/condiciones-oficiales";
import { EnlaceAlPliego } from "@/components/pliego/enlace-al-pliego";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useCondicionesOficiales,
  type CondicionesAmbito,
  type CondicionesOficiales,
} from "@/hooks/use-condiciones-oficiales";
import type { TenderFactSheet } from "@/hooks/use-tender-fact-sheet";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { formatCurrency, formatFechaExpediente, formatPercent } from "@/lib/utils";
import { useLecturaDelPliego } from "./use-lectura-del-pliego";

/**
 * Qué piden para presentarse: lotes, criterios, garantías y solvencia. Los
 * cuatro apartados salen siempre, venga el expediente de la fuente que venga,
 * y cada uno dice de dónde sale: del anuncio (`GET /condiciones-oficiales`,
 * v148), del pliego si el anuncio no lo trae, o qué falta para tenerlo.
 *
 * Antes vivían dentro de la ficha de los pliegos, debajo de su extracción, y
 * solo se veían abriendo la pestaña Pliegos. Son lo que decide si te presentas,
 * así que tienen sección propia en el inspector y en la ficha completa; la
 * ficha de los pliegos conserva el detalle de lo extraído, con sus citas.
 */

type Nivel = "h3" | "h4";

type LoteVisible = {
  numero?: string | null;
  titulo?: string | null;
  importe?: number | null;
  importe_tipo?: string | null;
  fecha_limite?: string | null;
};

/**
 * Si la lista vacía de lotes significa un solo contrato (C1.4): solo en los
 * feeds de los que se guardan. Un aviso TED los trae cuando se ha leído su XML,
 * que es también lo único que le pone el procedimiento
 * (`ted_sin_condiciones_leidas`). Los de la PSCP salen de su anuncio con las
 * condiciones: si hay unas, se ha leído.
 */
function lotesLeidos({ fuente, procedimiento }: LicitacionDetail, datos?: CondicionesOficiales): boolean {
  if (datos?.fuente === "pscp" && (datos.ambitos ?? []).length > 0) return true;
  if (fuente === "ted") return procedimiento != null;
  return fuente === "placsp" || fuente === "placsp_agregadas" || (fuente ?? "").startsWith("bulk_");
}

/** `vacio` es lo que dice una lista vacía; `null` mientras no se sabe. */
function FichaLotes({
  lotes,
  vacio,
  hint,
  as,
}: {
  lotes: LoteVisible[];
  vacio: React.ReactNode;
  hint?: string;
  as: Nivel;
}) {
  const id = React.useId();
  return (
    <section aria-labelledby={id}>
      <SectionTitle as={as} id={id} hint={hint}>
        Lotes
      </SectionTitle>
      {lotes.length === 0 ? (
        vacio == null ? (
          <Skeleton className="h-5 w-2/3" />
        ) : (
          <p className="text-tf-body text-muted-foreground text-pretty">{vacio}</p>
        )
      ) : (
        <ul className="divide-divider border-divider divide-y overflow-hidden rounded-xl border">
          {lotes.map((lote, i) => (
            <li key={`${lote.numero}-${i}`} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 px-3 py-2">
              {lote.numero && <span className="text-tf-micro text-muted-foreground font-mono">Lote {lote.numero}</span>}
              <span className="text-tf-body min-w-0 flex-[1_1_240px]">{lote.titulo ?? "Sin título publicado"}</span>
              {lote.importe != null && (
                <span className="tf-tnum text-tf-meta font-semibold">
                  {formatCurrency(lote.importe)}{" "}
                  {lote.importe_tipo === "sin_iva"
                    ? "sin IVA"
                    : lote.importe_tipo === "con_iva"
                      ? "con IVA"
                      : "IVA sin confirmar"}
                </span>
              )}
              {lote.fecha_limite && (
                <span className="tf-tnum text-tf-meta text-muted-foreground">
                  Límite {formatFechaExpediente(lote.fecha_limite)}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Una línea de lo extraído del pliego; su cita está en la sección Pliegos. */
type LineaDelPliego = { texto: string; detalle?: string | null; cifra?: string | null };

const importeDelPliego = (valor: number | null | undefined) => (valor != null ? formatCurrency(valor) : null);

/** Lo que toda ficha enseña de las condiciones, esté en el anuncio, en el pliego o en ninguno. */
const APARTADOS: Array<{
  titulo: string;
  enAnuncio: (ambito: CondicionesAmbito) => boolean;
  enPliego: (hechos: TenderFactSheet) => LineaDelPliego[];
}> = [
  {
    titulo: "Criterios de adjudicación",
    enAnuncio: (a) => (a.criterios ?? []).length > 0,
    enPliego: (h) =>
      (h.award_criteria ?? []).map((c) => ({
        texto: c.name,
        detalle: c.description,
        cifra: c.weight_pct != null ? formatPercent(c.weight_pct, Number.isInteger(c.weight_pct) ? 0 : 1) : null,
      })),
  },
  {
    titulo: "Garantías",
    enAnuncio: (a) => (a.garantias ?? []).length > 0,
    enPliego: (h) => (h.guarantees ?? []).map((g) => ({ texto: g.description, cifra: importeDelPliego(g.amount_eur) })),
  },
  {
    // Una sola: la clasificación empresarial acredita la técnica y la económica.
    titulo: "Solvencia",
    enAnuncio: (a) => (a.solvencia ?? []).length > 0,
    enPliego: (h) => [
      ...(h.technical_solvency ?? []).map((s) => ({ texto: s.description })),
      ...(h.economic_solvency ?? []).map((s) => ({ texto: s.description, cifra: importeDelPliego(s.amount_eur) })),
    ],
  },
];

/** Un apartado que el anuncio no trae: lo que dice el pliego o qué falta para tenerlo. */
function ApartadoDelPliego({
  titulo,
  licitacionId,
  lineas,
  pliego,
  as,
}: {
  titulo: string;
  licitacionId: string;
  lineas: LineaDelPliego[];
  pliego: ReturnType<typeof useLecturaDelPliego>;
  as: Nivel;
}) {
  const id = React.useId();
  return (
    <section aria-labelledby={id}>
      <SectionTitle as={as} id={id} hint={lineas.length > 0 ? pliego.origen : undefined}>
        {titulo}
      </SectionTitle>
      {pliego.isPending ? (
        <Skeleton className="h-5 w-2/3" />
      ) : lineas.length === 0 ? (
        <p className="text-tf-body text-muted-foreground text-pretty">
          {pliego.falta} <EnlaceAlPliego licitacionId={licitacionId} />
        </p>
      ) : (
        <ul className="divide-divider border-divider divide-y overflow-hidden rounded-xl border">
          {lineas.map((linea, i) => (
            <li key={i} className="flex items-start justify-between gap-3 px-3 py-2">
              <div className="min-w-0">
                <p className="text-tf-body">{linea.texto}</p>
                {linea.detalle && linea.detalle !== linea.texto && (
                  <p className="text-tf-meta text-muted-foreground">{linea.detalle}</p>
                )}
              </div>
              {linea.cifra && (
                <Badge size="sm" className="tf-tnum flex-none">
                  {linea.cifra}
                </Badge>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function FichaRequisitos({ licitacion: l, as = "h3" }: { licitacion: LicitacionDetail; as?: Nivel }) {
  const { data, isPending, error, refetch } = useCondicionesOficiales(l.id_externo);
  const pliego = useLecturaDelPliego(l.id_externo);
  const ambitos = data?.ambitos ?? [];
  const propios: LoteVisible[] = l.lotes ?? [];
  // Un expediente sin lotes propios puede tenerlos en su aviso TED o en el pliego.
  // shortcut: un aviso con lotes que no publica condiciones no trae ámbitos, y
  // aquí se lee como un solo contrato; subirlo si la API da los lotes del aviso.
  const delAnuncio: LoteVisible[] = ambitos.flatMap((a) =>
    a.lote_numero != null ? [{ numero: a.lote_numero, titulo: a.lote_titulo }] : [],
  );
  const leidos = lotesLeidos(l, data);
  const delPliego: LoteVisible[] = (pliego.hechos?.lots ?? []).map((lote) => ({
    numero: lote.lot_number,
    titulo: lote.name ?? lote.description,
    importe: lote.amount_eur,
  }));
  // Donde el anuncio no trae división, un único «lote» del pliego es el contrato entero.
  const divididoEnPliego = delPliego.length > (leidos ? 1 : 0);
  const lotes = [propios, delAnuncio, divididoEnPliego ? delPliego : []].find((lista) => lista.length > 0) ?? [];
  return (
    <div className="flex flex-col gap-5">
      {/* «Sin división en lotes» solo se dice con las respuestas delante:
          mientras cargan o si fallan, no se sabe. */}
      {(lotes.length > 0 || error == null) && (
        <FichaLotes
          lotes={lotes}
          vacio={
            isPending || pliego.isPending ? null : leidos ? (
              "Un solo contrato, sin división en lotes."
            ) : (
              <>
                {pliego.falta} <EnlaceAlPliego licitacionId={l.id_externo} />
              </>
            )
          }
          hint={lotes === delPliego ? pliego.origen : undefined}
          as={as}
        />
      )}
      {isPending ? (
        <div className="space-y-2" aria-hidden="true">
          <Skeleton className="h-4 w-1/3" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      ) : error != null || !data ? (
        <PanelError
          variant="inline"
          title="No se pudo leer la publicación oficial"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : (
        <>
          <CondicionesOficialesBloque datos={data} licitacionId={l.id_externo} />
          {APARTADOS.filter((apartado) => !ambitos.some(apartado.enAnuncio)).map((apartado) => (
            <ApartadoDelPliego
              key={apartado.titulo}
              titulo={apartado.titulo}
              licitacionId={l.id_externo}
              lineas={pliego.hechos ? apartado.enPliego(pliego.hechos) : []}
              pliego={pliego}
              as={as}
            />
          ))}
        </>
      )}
    </div>
  );
}
