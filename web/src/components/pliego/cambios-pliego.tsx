"use client";

import * as React from "react";
import { PanelError, SectionTitle } from "@/components/console/panel";
import { ComparacionVersiones, nombreDe } from "@/components/pliego/comparacion-versiones";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { useCambiosPliego, type CambioAnuncio, type CambiosPliego as Cambios } from "@/hooks/use-cambios-pliego";
import type { EvidenceRef } from "@/lib/api-types";
import { ANCLA_CAMBIOS } from "@/lib/documento-nuevo";
import { formatCurrency, formatDate, formatDateTime, formatFechaExpediente } from "@/lib/utils";

/**
 * CU-47 — qué cambió cuando el órgano rectificó el pliego.
 *
 * Todo viene resuelto de `GET /cambios-pliego` (ADR-014): aquí no se compara ni
 * se clasifica nada. Lo que no se pudo comparar o emparejar se dice con su
 * motivo, y sin nada que contar queda una línea, no un panel vacío.
 */

function valorDelAnuncio(cambio: CambioAnuncio, valor: string | number): string {
  if (typeof valor === "number") return formatCurrency(valor);
  const [antes, despues] = [cambio.antes, cambio.despues].map((v) => formatFechaExpediente(String(v)));
  // Si solo se movió la hora, el día a secas diría «15 ene → 15 ene».
  return antes === despues ? formatDateTime(valor) : formatFechaExpediente(valor);
}

function CambiosDelAnuncio({ cambios }: { cambios: CambioAnuncio[] }) {
  if (cambios.length === 0) return null;
  return (
    <ul className="space-y-1">
      {cambios.map((cambio, i) => (
        <li key={i} className="text-tf-body">
          {cambio.campo === "fecha_limite" ? "Fecha límite" : "Importe"} del anuncio:{" "}
          <del className="tf-tnum text-muted-foreground">
            <span className="sr-only">antes </span>
            {valorDelAnuncio(cambio, cambio.antes)}
          </del>{" "}
          <ins className="tf-tnum font-medium no-underline">
            <span className="sr-only">ahora </span>
            {valorDelAnuncio(cambio, cambio.despues)}
          </ins>
          <span className="text-tf-meta text-muted-foreground"> · {formatDate(cambio.detectado_at)}</span>
        </li>
      ))}
    </ul>
  );
}

function DocumentosNuevos({ documentos }: { documentos: NonNullable<Cambios["documentos_nuevos"]> }) {
  if (documentos.length === 0) return null;
  return (
    <div>
      <p className="text-tf-meta text-muted-foreground">
        {documentos.length === 1
          ? "Documento nuevo, que no sustituye a otro:"
          : "Documentos nuevos, que no sustituyen a otros:"}
      </p>
      <ul className="mt-1 space-y-0.5">
        {documentos.map((doc) => (
          <li key={doc.id} className="text-tf-body break-words">
            {nombreDe(doc)}
            <span className="text-tf-meta text-muted-foreground"> · {formatDate(doc.detectado_at)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Contenido({ datos, licitacionId }: { datos: Cambios; licitacionId: string }) {
  const [pagina, setPagina] = React.useState<{ cita: EvidenceRef; documento: string } | null>(null);
  const anuncio = datos.cambios_anuncio ?? [];
  const comparaciones = datos.comparaciones ?? [];
  const sinSustituto = datos.sin_sustituto ?? [];
  const nuevos = datos.documentos_nuevos ?? [];

  if (anuncio.length + comparaciones.length + sinSustituto.length + nuevos.length === 0) {
    return (
      <p className="text-tf-meta text-muted-foreground">
        No se ha detectado ningún cambio en el pliego ni en el anuncio.
      </p>
    );
  }
  return (
    <div className="space-y-4">
      {datos.acciones?.length ? (
        <div>
          <h4 className="text-tf-body font-medium">Antes de mantener la decisión</h4>
          <ul className="text-tf-meta mt-1 list-disc space-y-1 pl-5">
            {datos.acciones.map((accion) => (
              <li key={accion}>{accion}</li>
            ))}
          </ul>
        </div>
      ) : null}
      <CambiosDelAnuncio cambios={anuncio} />
      {comparaciones.map((comparacion) => (
        <ComparacionVersiones
          key={comparacion.anterior.id}
          comparacion={comparacion}
          onVerPagina={(cita, documento) => setPagina({ cita, documento })}
        />
      ))}
      <DocumentosNuevos documentos={nuevos} />
      {sinSustituto.map(({ documento, motivo }) => (
        <p key={documento.id} className="text-tf-meta text-muted-foreground max-w-[75ch] break-words">
          {nombreDe(documento)} se retiró el {formatDate(documento.retirado_at)}
          {motivo === "ambiguo"
            ? ", y hay más de un documento que podría sustituirlo: no lo comparamos para no mezclar versiones."
            : ", y ningún documento posterior se le parece lo bastante como para darlo por su sustituto."}
        </p>
      ))}
      {pagina && (
        <PaginaPliegoDialog
          licitacionId={licitacionId}
          cita={pagina.cita}
          nombreDocumento={pagina.documento}
          onClose={() => setPagina(null)}
        />
      )}
    </div>
  );
}

export function CambiosPliego({ licitacionId }: { licitacionId: string }) {
  const consulta = useCambiosPliego(licitacionId);
  const seccion = React.useRef<HTMLElement>(null);
  const { data, error } = consulta;

  // El aviso enlaza aquí con ancla, y el navegador la busca antes de que la
  // ficha haya cargado: se lleva a la vista cuando el bloque ya existe.
  React.useEffect(() => {
    if (data && window.location.hash === `#${ANCLA_CAMBIOS}`) {
      seccion.current?.scrollIntoView({ block: "start" });
    }
  }, [data]);

  // Sin documentos ni historial no hay de qué decir que «no cambió».
  if (data && !data.con_documentos && !data.cambios_anuncio?.length) return null;

  return (
    <section ref={seccion} id={ANCLA_CAMBIOS} aria-label="Qué cambió" className="mt-6 scroll-mt-16">
      <SectionTitle as="h3">Qué cambió</SectionTitle>
      {data ? (
        <Contenido datos={data} licitacionId={licitacionId} />
      ) : error ? (
        <PanelError
          variant="inline"
          title="No se pudo consultar qué cambió en el pliego"
          error={error}
          onRetry={() => void consulta.refetch()}
        />
      ) : (
        <div aria-busy="true">
          <Skeleton className="h-4 w-2/3" />
        </div>
      )}
    </section>
  );
}
