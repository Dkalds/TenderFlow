"use client";

import * as React from "react";
import { PanelError, SectionTitle } from "@/components/console/panel";
import { CondicionesOficialesBloque } from "@/components/pliego/condiciones-oficiales";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useCondicionesOficiales, type CondicionesAmbito } from "@/hooks/use-condiciones-oficiales";
import type { TenderFactSheet } from "@/hooks/use-tender-fact-sheet";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { formatCurrency, formatDate, formatPercent } from "@/lib/utils";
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

type LoteVisible = { numero: string; titulo?: string | null; importe?: number | null; fecha_limite?: string | null };

/** Conectores que no guardan lotes: ahí una lista vacía no dice que no los haya. */
const FUENTES_SIN_LOTES = new Set(["pscp", "euskadi_rss", "galicia_rss"]);

/**
 * Si la lista vacía de lotes significa un solo contrato (C1.4). Un aviso TED
 * los trae cuando se ha leído su XML, que es también lo único que le pone el
 * procedimiento (`ted_sin_condiciones_leidas`).
 */
function lotesLeidos(l: LicitacionDetail): boolean {
  if (l.fuente === "ted") return l.procedimiento != null;
  return !FUENTES_SIN_LOTES.has(l.fuente ?? "");
}

function FichaLotes({ lotes, vacio, hint, as }: { lotes: LoteVisible[]; vacio: string; hint?: string; as: Nivel }) {
  const id = React.useId();
  return (
    <section aria-labelledby={id}>
      <SectionTitle as={as} id={id} hint={hint}>
        Lotes
      </SectionTitle>
      {lotes.length === 0 ? (
        <p className="text-tf-body text-muted-foreground">{vacio}</p>
      ) : (
        <ul className="divide-y divide-divider overflow-hidden rounded-xl border border-divider">
          {lotes.map((lote, i) => (
            <li key={`${lote.numero}-${i}`}className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 px-3 py-2">
              <span className="font-mono text-tf-micro text-muted-foreground">Lote {lote.numero}</span>
              <span className="min-w-0 flex-[1_1_240px] text-tf-body">{lote.titulo ?? "Sin título publicado"}</span>
              {lote.importe != null && (
                <span className="tf-tnum text-tf-meta font-semibold">{formatCurrency(lote.importe)}</span>
              )}
              {lote.fecha_limite && (
                <span className="tf-tnum text-tf-meta text-muted-foreground">
                  Límite {formatDate(lote.fecha_limite)}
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
  lineas,
  pliego,
  as,
}: {
  titulo: string;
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
      {pliego.isLoading ? (
        <Skeleton className="h-5 w-2/3" />
      ) : lineas.length === 0 ? (
        <p className="text-tf-body text-muted-foreground text-pretty">{pliego.falta}</p>
      ) : (
        <ul className="divide-y divide-divider overflow-hidden rounded-xl border border-divider">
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
  const { data, isLoading, error, refetch } = useCondicionesOficiales(l.id_externo);
  const pliego = useLecturaDelPliego(l.id_externo);
  const ambitos = data?.ambitos ?? [];
  const propios: LoteVisible[] = l.lotes ?? [];
  // Un expediente sin lotes propios puede tenerlos en su aviso TED o en el pliego.
  // shortcut: un aviso con lotes que no publica condiciones no trae ámbitos, y
  // aquí se lee como un solo contrato; subirlo si la API da los lotes del aviso.
  const delAnuncio: LoteVisible[] = ambitos.flatMap((a) =>
    a.lote_numero != null ? [{ numero: a.lote_numero, titulo: a.lote_titulo }] : [],
  );
  // El pliego solo habla de lotes donde el anuncio no lo ha hecho: manda el dato publicado.
  const leidos = lotesLeidos(l);
  const delPliego: LoteVisible[] = (leidos ? [] : (pliego.hechos?.lots ?? [])).flatMap((lote) =>
    lote.lot_number ? [{ numero: lote.lot_number, titulo: lote.name ?? lote.description, importe: lote.amount_eur }] : [],
  );
  const lotes = [propios, delAnuncio, delPliego].find((lista) => lista.length > 0) ?? [];
  return (
    <div className="flex flex-col gap-5">
      {/* «Sin división en lotes» solo se dice con las respuestas delante:
          mientras cargan o si fallan, no se sabe. */}
      {(lotes.length > 0 || (data != null && (leidos || !pliego.isLoading))) && (
        <FichaLotes
          lotes={lotes}
          vacio={leidos ? "Un solo contrato, sin división en lotes." : pliego.falta}
          hint={lotes === delPliego ? pliego.origen : undefined}
          as={as}
        />
      )}
      {isLoading ? (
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
