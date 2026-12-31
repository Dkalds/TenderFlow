"use client";

import * as React from "react";
import { ExternalLink } from "lucide-react";
import { ExtraerPliegoBoton, useExtraerPliego } from "@/components/ficha/ficha-oportunidad";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import type { CondicionesOficiales } from "@/hooks/use-condiciones-oficiales";
import { urlHttp } from "@/lib/url-http";
import { formatDate, formatNumber } from "@/lib/utils";
import { useLecturaDelPliego } from "./use-lectura-del-pliego";

/**
 * De dónde sale lo que hay en Requisitos: el anuncio y el pliego, con qué se ha
 * leído de cada uno y lo que se puede hacer con él. Va arriba y una sola vez;
 * debajo, cada lista solo dice de cuál de los dos es.
 */

function Fuente({ nombre, children, accion }: { nombre: string; children: React.ReactNode; accion?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 py-2.5">
      <dt className="text-tf-body w-16 flex-none font-semibold">{nombre}</dt>
      <dd className="text-tf-meta text-muted-foreground min-w-0 flex-[1_1_12rem] text-pretty">{children}</dd>
      {accion && <dd className="flex-none">{accion}</dd>}
    </div>
  );
}

function FuenteAnuncio({ datos, licitacionId }: { datos: CondicionesOficiales; licitacionId: string }) {
  const publicacion = urlHttp(datos.url_publicacion);
  const plataforma = (datos.fuente ?? "placsp").toUpperCase();
  const leido = (datos.ambitos ?? []).length > 0;
  return (
    <Fuente
      nombre="Anuncio"
      accion={
        publicacion && (
          <a
            href={publicacion}
            target="_blank"
            rel="noopener noreferrer"
            className="text-tf-meta text-primary inline-flex items-center gap-1 font-medium hover:underline"
          >
            Ver la publicación en {plataforma}
            <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
            <AvisoPestanaNueva />
          </a>
        )
      }
    >
      {!leido
        ? "Sin condiciones leídas."
        : datos.actualizado
          ? `${plataforma}, leído el ${formatDate(datos.actualizado)}.`
          : `${plataforma}.`}
      {leido && datos.licitacion_id !== licitacionId && (
        <>
          {" "}
          {datos.fuente === "ted"
            ? "Es el anuncio de este contrato en el Diario Oficial de la UE: la plataforma de origen no publica las condiciones."
            : `Es el del expediente original ${datos.licitacion_id}: esta licitación es su republicación.`}
        </>
      )}
    </Fuente>
  );
}

function FuentePliego({ licitacionId }: { licitacionId: string }) {
  const { ficha, hechos, isPending, caida, reintentar } = useLecturaDelPliego(licitacionId);
  const { extrayendo, etapa, extraer } = useExtraerPliego(licitacionId);
  if (extrayendo) {
    return (
      <Fuente nombre="Pliego" accion={<ExtraerPliegoBoton licitacionId={licitacionId} />}>
        <span role="status">{etapa ?? "Descargando y leyendo los pliegos…"}</span> Puedes seguir navegando: aparecerá
        aquí.
      </Fuente>
    );
  }
  if (isPending) {
    return (
      <Fuente nombre="Pliego">
        <Skeleton className="h-4 w-2/3" />
      </Fuente>
    );
  }
  if (ficha && hechos) {
    return (
      <Fuente
        nombre="Pliego"
        accion={
          <Button type="button" variant="quiet" size="sm" onClick={() => void extraer()}>
            Volver a extraer
          </Button>
        }
      >
        {ficha.field_count > 0
          ? `${formatNumber(ficha.field_count)} datos extraídos, cada uno con su página.`
          : "Leído, sin datos que se puedan citar."}
        {/* Un anuncio TED que reenvía un expediente de PLACSP no trae pliegos:
            la API devuelve la ficha del expediente original, y se dice. */}
        {ficha.licitacion_id !== licitacionId && (
          <>
            {" "}
            Son los pliegos del expediente original {ficha.licitacion_id}: esta licitación es su republicación y no
            publica documentos propios.
          </>
        )}
      </Fuente>
    );
  }
  if (caida) {
    return (
      <Fuente
        nombre="Pliego"
        accion={
          <Button type="button" variant="outline" size="sm" onClick={() => void reintentar()}>
            Reintentar
          </Button>
        }
      >
        No se pudo consultar lo extraído.
      </Fuente>
    );
  }
  return (
    <Fuente nombre="Pliego" accion={<ExtraerPliegoBoton licitacionId={licitacionId} />}>
      Sin extraer. De ahí salen el equipo, las certificaciones, las penalizaciones y la documentación, con su página.
      {ficha?.error_detail && (
        // El motivo del último fallo es técnico: plegado, para soporte.
        <details className="mt-1">
          <summary className="text-destructive cursor-pointer">El último intento falló</summary>
          <p className="text-tf-micro mt-1 font-mono break-all">{ficha.error_detail}</p>
        </details>
      )}
    </Fuente>
  );
}

export function FuentesDeRequisitos({
  anuncio,
  licitacionId,
}: {
  /** Sin ella (cargando o con la lectura caída) solo se pinta el pliego. */
  anuncio: CondicionesOficiales | undefined;
  licitacionId: string;
}) {
  return (
    <dl
      aria-label="De dónde salen los requisitos"
      className="divide-divider divide-y [&>*:first-child]:pt-0 [&>*:last-child]:pb-0"
    >
      {anuncio && <FuenteAnuncio datos={anuncio} licitacionId={licitacionId} />}
      <FuentePliego licitacionId={licitacionId} />
    </dl>
  );
}
