"use client";

import * as React from "react";
import { PanelError, PanelTitle, SUPERFICIE_PANEL } from "@/components/console/panel";
import { FeedbackButtons } from "@/components/feedback-buttons";
import {
  Criterios,
  DetalleDelPliego,
  Falta,
  ListaDeFilas,
  ListaDeRequisitos,
  Seccion,
} from "@/components/ficha/requisitos-apartados";
import {
  APARTADOS,
  CRITERIOS,
  limiteDeLotes,
  lotesDe,
  sinLoContrastado,
  type ClaveGrupo,
} from "@/components/ficha/requisitos-datos";
import { FuentesDeRequisitos } from "@/components/ficha/requisitos-fuentes";
import { Indicios } from "@/components/ficha/requisitos-indicios";
import { EnlaceAlPliego } from "@/components/pliego/enlace-al-pliego";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useCondicionesOficiales, type CondicionesOficiales } from "@/hooks/use-condiciones-oficiales";
import { useChecklistLicitacion } from "@/hooks/use-licitacion";
import { useFactSheetDocumentos } from "@/hooks/use-tender-fact-sheet";
import type { EvidenceRef } from "@/lib/api-types";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { cn } from "@/lib/utils";
import { useLecturaDelPliego } from "./use-lectura-del-pliego";

type Variante = "inspector" | "completa";

/** De dónde sale todo y en qué lotes se parte, y los tres grupos de lo que piden. */
type BloqueRequisitos = "fuentes" | "ganar" | ClaveGrupo;
const BLOQUES: readonly BloqueRequisitos[] = ["fuentes", "ganar", "presentarte", "contrato"];

/** En la ficha completa cada bloque es su propia hoja; en el inspector los separa el aire. */
const HOJA = `${SUPERFICIE_PANEL} px-4 py-4 md:px-5`;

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

function Bloque({ titulo, variante, children }: { titulo: string; variante: Variante; children: React.ReactNode }) {
  const id = React.useId();
  return (
    <section aria-labelledby={id} className={cn("@container", variante === "completa" && HOJA)}>
      <PanelTitle as="h3" id={id} title={titulo} />
      {/* A dos columnas en cuanto caben: apilados, los diez apartados no se abarcan. */}
      <div className="grid items-start gap-x-8 gap-y-5 @2xl:grid-cols-2 [&>*:only-child]:col-span-full">{children}</div>
    </section>
  );
}

/**
 * Todo lo que piden, en un solo sitio: con qué se gana, qué hace falta para
 * presentarse y a qué obliga el contrato. Junta el anuncio
 * (`GET /condiciones-oficiales`) y lo extraído del pliego
 * (`GET /ficha-pliego`), que hasta 2026-12 vivían en pestañas distintas.
 *
 * Las dos fuentes no se mezclan en una misma lista: dentro de cada apartado,
 * cada una va bajo su nombre. Lotes, criterios, garantías y solvencia salen
 * siempre, venga el expediente de donde venga, aunque sea para decir qué falta.
 */
export function FichaRequisitos({
  licitacion: l,
  variante = "inspector",
  sinContrastados = false,
  bloques = BLOQUES,
}: {
  licitacion: LicitacionDetail;
  variante?: Variante;
  /** La pantalla ya los compara con tu capacidad en otro sitio: aquí va el resto. */
  sinContrastados?: boolean;
  /** Cuáles enseña, si la pantalla los reparte: la ficha de la oportunidad pone cada uno en su vista. */
  bloques?: readonly BloqueRequisitos[];
}) {
  const id = l.id_externo;
  const { data, isPending, error, refetch } = useCondicionesOficiales(id);
  const pliego = useLecturaDelPliego(id);
  const { hechos } = pliego;
  const checklist = useChecklistLicitacion(id);
  const documentos = useFactSheetDocumentos(id);
  const [cita, setCita] = React.useState<EvidenceRef | null>(null);

  const docs = new Map((documentos.data?.items ?? []).map((doc) => [doc.id, doc]));
  const docDeLaCita = cita ? docs.get(cita.documento_id) : undefined;
  const ambitos = data ? (data.ambitos ?? []) : null;
  const leidos = lotesLeidos(l, data);
  const { publicados, delPliego } = lotesDe(l.lotes ?? [], ambitos ?? [], hechos, leidos);
  const limite = limiteDeLotes(l, publicados.length);
  const citables = { documentos: docs, verCita: setCita };
  const comun = { ambitos, pliego, licitacionId: id, ...citables };
  const familias = checklist.data?.familias ?? [];

  const conAlgo = (sinContrastados ? sinLoContrastado(APARTADOS, familias, { ambitos, hechos }) : APARTADOS).filter(
    (a) => (a.delAnuncio && ambitos) || (hechos && a.delPliego(hechos).length > 0),
  );
  const conFuentes = bloques.includes("fuentes");
  /** Un bloque de listas, con sus columnas; sin nada que listar, ni el título: lo que falta ya lo dicen las fuentes. */
  const bloqueDeListas = (titulo: string, grupo: ClaveGrupo) => {
    const columnas = ([1, 2] as const)
      .map((columna) => conAlgo.filter((a) => a.grupo === grupo && a.columna === columna))
      .filter((apartados) => apartados.length > 0);
    if (columnas.length === 0 && conFuentes) return null;
    return (
      <Bloque titulo={titulo} variante={variante}>
        {columnas.length === 0 && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <Falta pliego={pliego} licitacionId={id} />
            {pliego.caida && (
              <Button type="button" variant="outline" size="sm" onClick={() => void pliego.reintentar()}>
                Reintentar
              </Button>
            )}
          </div>
        )}
        {columnas.map((apartados) => (
          <div key={apartados[0]?.columna} className="flex min-w-0 flex-col gap-5">
            {apartados.map((apartado) => (
              <ListaDeRequisitos key={apartado.titulo} apartado={apartado} familias={familias} {...comun} />
            ))}
          </div>
        ))}
      </Bloque>
    );
  };
  // Los que publica el anuncio ya dicen en su sitio que faltan, salvo que no se haya podido leer.
  const enSuSitio = (a: { delAnuncio?: unknown }) => a.delAnuncio != null && (ambitos != null || isPending);
  const hayLotes = publicados.length > 0 || delPliego.length > 0;
  const sinLocalizar = hechos
    ? [
        ...(hayLotes || error == null ? [] : ["Lotes"]),
        ...[CRITERIOS, ...APARTADOS]
          .filter((a) => !enSuSitio(a) && a.delPliego(hechos).length === 0)
          .map((a) => a.titulo),
      ]
    : [];

  const fallo = error != null && !data && (
    <PanelError
      variant="inline"
      title="No se pudo leer la publicación oficial"
      error={error}
      onRetry={() => void refetch()}
    />
  );

  return (
    <div className={cn("flex flex-col", variante === "completa" ? "gap-5" : "gap-7")}>
      {!conFuentes ? (
        fallo && <div className={cn(variante === "completa" && HOJA)}>{fallo}</div>
      ) : (
        <div className={cn("flex flex-col gap-4", variante === "completa" && HOJA)}>
          {/* En el inspector la pestaña ya lleva este nombre. */}
          {variante === "completa" && (
            <PanelTitle as="h3" title="Requisitos" hint="Lo que piden el anuncio y el pliego" className="-mb-1" />
          )}
          <FuentesDeRequisitos anuncio={data} licitacionId={id} />
          {fallo}
          {data && <Indicios indicios={data.indicios ?? []} plazo={data.plazo_recurso ?? null} />}
          {/* «Sin división en lotes» solo se dice con las respuestas delante:
              mientras cargan o si fallan, no se sabe. */}
          {(hayLotes || error == null) && (
            <Seccion
              titulo="Lotes"
              origen={publicados.length === 0 && delPliego.length > 0 ? pliego.origen : undefined}
            >
              {publicados.length > 0 ? (
                <>
                  {limite && <p className="text-tf-body mb-1 font-medium">{limite}</p>}
                  <ListaDeFilas items={publicados} familias={[]} {...citables} />
                  {delPliego.length > 0 && (
                    <DetalleDelPliego n={delPliego.length}>
                      <ListaDeFilas items={delPliego} familias={[]} {...citables} />
                    </DetalleDelPliego>
                  )}
                </>
              ) : delPliego.length > 0 ? (
                <ListaDeFilas items={delPliego} familias={[]} {...citables} />
              ) : isPending || pliego.isPending ? (
                <Skeleton className="h-5 w-2/3" />
              ) : leidos ? (
                <p className="text-tf-body text-muted-foreground">Un solo contrato, sin división en lotes.</p>
              ) : (
                <Falta pliego={pliego} licitacionId={id} />
              )}
            </Seccion>
          )}
        </div>
      )}

      {isPending ? (
        <div className="space-y-2" aria-hidden="true">
          <Skeleton className="h-4 w-1/3" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      ) : (
        <>
          {bloques.includes("ganar") && (ambitos || (hechos?.award_criteria ?? []).length > 0) && (
            <Bloque titulo="Con qué se gana" variante={variante}>
              <Criterios {...comun} />
            </Bloque>
          )}
          {bloques.includes("presentarte") && bloqueDeListas("Para presentarte", "presentarte")}
          {bloques.includes("contrato") && bloqueDeListas("Durante el contrato", "contrato")}
        </>
      )}

      {conFuentes && hechos && (
        <div className="flex flex-col gap-3">
          {sinLocalizar.length > 0 && (
            <p className="text-tf-meta text-muted-foreground text-pretty">
              No localizado con certeza en el pliego: {sinLocalizar.join(" · ")}. <EnlaceAlPliego licitacionId={id} />
            </p>
          )}
          {/* El de la ficha servida: en una republicación, el expediente original. */}
          <FeedbackButtons modo="ficha" licitacionId={pliego.ficha?.licitacion_id ?? id} />
        </div>
      )}

      {/* Montado solo con una cita abierta: cerrado no pide nada. */}
      {cita && (
        <PaginaPliegoDialog
          licitacionId={id}
          cita={cita}
          nombreDocumento={docDeLaCita ? (docDeLaCita.filename ?? docDeLaCita.tipo) : null}
          onClose={() => setCita(null)}
        />
      )}
    </div>
  );
}
