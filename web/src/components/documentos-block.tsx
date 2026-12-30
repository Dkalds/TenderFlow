"use client";

import { SectionTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useFactSheetDocumentos } from "@/hooks/use-tender-fact-sheet";
import type { DocumentoSummary } from "@/lib/api-types";
import { documentosNuevos } from "@/lib/documento-nuevo";
import { urlHttp } from "@/lib/url-http";
import { ExternalLink, FileText } from "lucide-react";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { cn, formatDate, formatDateTime, formatTamano } from "@/lib/utils";

const TIPO_LABELS: Record<string, string> = {
  legal: "Pliego administrativo (PCAP)",
  technical: "Pliego técnico (PPT)",
  additional: "Documento adicional",
  acta: "Acta",
};

function hostDe(url: string): string {
  try {
    return new URL(url).hostname.toLowerCase();
  } catch {
    return "";
  }
}

function enDominio(host: string, dominio: string): boolean {
  return host === dominio || host.endsWith(`.${dominio}`);
}

/** Texto del enlace a `licitacion.url`. Cada fuente enlaza su propia
 *  plataforma: un aviso TED lleva a la del comprador o a su anuncio, y uno de
 *  Cataluña a la PSCP, así que «la ficha de PLACSP» no valía para todos. */
function textosFicha(url: string): { ver: string; verTodos: string } {
  const host = hostDe(url);
  if (enDominio(host, "contrataciondelestado.es")) {
    return { ver: "Ver en la ficha de PLACSP", verTodos: "Ver todos en la ficha de PLACSP" };
  }
  if (enDominio(host, "contractaciopublica.cat") || enDominio(host, "contractaciopublica.gencat.cat")) {
    return { ver: "Ver en la ficha de la PSCP", verTodos: "Ver todos en la ficha de la PSCP" };
  }
  if (enDominio(host, "ted.europa.eu")) {
    return { ver: "Ver el anuncio en TED", verTodos: "Ver el anuncio en TED" };
  }
  return { ver: "Ver en la plataforma del comprador", verTodos: "Ver todos en la plataforma del comprador" };
}

/** El anuncio TED entra como documento `additional` (la columna `tipo` no
 *  admite otro valor), pero no es un adjunto del pliego: se nombra por lo que es. */
function etiquetaTipo(doc: DocumentoSummary): string {
  if (enDominio(hostDe(doc.uri), "ted.europa.eu")) return "Anuncio publicado en TED";
  return TIPO_LABELS[doc.tipo] ?? doc.tipo;
}

/** Enlace a la ficha del expediente en la plataforma de origen.
 *
 *  Es el único enlace estable que tenemos: `licitaciones.url` existe para el
 *  100% de las filas y no caduca, a diferencia de las URIs de los adjuntos. */
function EnlaceFicha({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="text-tf-meta text-primary inline-flex items-center gap-1 hover:underline"
    >
      {children}
      <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
      <AvisoPestanaNueva />
    </a>
  );
}

/** Bloque "Documentos" del detail panel: metadatos de los pliegos/adjuntos
 *  parseados por el scraper, con enlace a la fuente original (no se sirven
 *  copias propias — ver plan Pliegos+RAG en docs/IMPROVEMENT_BACKLOG.md).
 *
 *  Sobre `status === "error"`: se marca visualmente pero **el enlace se
 *  conserva**. `status` mezcla dos cosas distintas —el token de PLACSP caducó,
 *  o el fichero se descargó pero nuestro extractor no supo leerlo (.docx, .zip,
 *  escaneados sin OCR)— y en el segundo caso, que es aproximadamente uno de
 *  cada cuatro, el enlace abre perfectamente en el navegador. Romperlo sería
 *  peor que la nota de aviso. Por eso el bloque ofrece además la ficha del
 *  expediente (`fichaUrl`), que es la salida buena cuando el enlace directo ya
 *  no responde.
 *
 *  Sobre `sin_publicar`: ahí el enlace **sí se quita**. PLACSP referencia el
 *  pliego desde que publica el anuncio de licitación, pero su servlet contesta
 *  «Error 500» a esos enlaces hasta que publica el pliego —60 de 60 en la
 *  medición del 2026-10-04—, así que el enlace no abre nada y el motivo no es
 *  que haya caducado. Se enseña el nombre, que ya dice qué va a publicarse, y
 *  la salida sigue siendo la ficha del expediente. */
export function DocumentosBlock({
  licitacionId,
  fichaUrl: fichaCruda,
}: {
  licitacionId: string;
  /** Deeplink a la ficha del expediente (`licitacion.url`). Sin él el bloque
   *  mantiene el comportamiento anterior: si no hay documentos, no se pinta. */
  fichaUrl?: string | null;
}) {
  // Mismo hook que la ficha del expediente: compartían la clave
  // `["documentos", licitacionId]` con dos `queryFn` copiadas, que es la forma
  // en la que una de las dos deriva sin que nada avise.
  const { data, isLoading } = useFactSheetDocumentos(licitacionId);
  // `licitacion.url` también la escribe quien publica: misma comprobación que los adjuntos.
  const fichaUrl = urlHttp(fichaCruda);

  const todos: DocumentoSummary[] = data?.items ?? [];
  // Lo que la plataforma retiró o sustituyó no es el pliego vigente: va aparte,
  // plegado, y no cuenta para nada de lo de arriba.
  const items = todos.filter((doc) => !doc.retirado_at);
  const retirados = todos.filter((doc) => doc.retirado_at);
  // F5.1: el documento que llegó después del primer lote se marca «Nuevo»
  // siete días — es el que avisó la campana, y aquí es donde se busca.
  const nuevos = documentosNuevos(items);

  // Sin la respuesta delante no se sabe si hay pliegos: no se niega que los haya.
  if (!data && (isLoading || fichaUrl)) {
    return (
      <div className="mt-6 space-y-2">
        <SectionTitle as="h3">Documentos</SectionTitle>
        {isLoading ? (
          <Skeleton className="h-5 w-2/3" />
        ) : (
          <p className="text-tf-meta text-muted-foreground">No se pudieron consultar los documentos.</p>
        )}
        {fichaUrl && <EnlaceFicha href={fichaUrl}>{textosFicha(fichaUrl).ver}</EnlaceFicha>}
      </div>
    );
  }

  if (items.length === 0) {
    if (!fichaUrl) {
      return retirados.length > 0 ? (
        <div className="mt-6 space-y-2">
          <SectionTitle as="h3">Documentos</SectionTitle>
          <VersionesRetiradas documentos={retirados} />
        </div>
      ) : null;
    }
    return (
      <div className="mt-6 space-y-2">
        <SectionTitle as="h3">Documentos</SectionTitle>
        <p className="text-tf-meta text-muted-foreground">
          No hemos indexado pliegos de este expediente. Pueden estar publicados en la ficha de la plataforma de
          contratación.
        </p>
        <EnlaceFicha href={fichaUrl}>{textosFicha(fichaUrl).ver}</EnlaceFicha>
        <VersionesRetiradas documentos={retirados} />
      </div>
    );
  }

  const haySinPublicar = items.some((doc) => doc.sin_publicar);
  const faltan = ["legal", "technical"].filter((tipo) => !items.some((doc) => doc.tipo === tipo));

  return (
    <div className="mt-6 space-y-3">
      <SectionTitle as="h3">Documentos</SectionTitle>
      <p className="text-tf-meta text-muted-foreground">
        {data?.comprobado_at
          ? `Listado comprobado en origen: ${formatDateTime(data.comprobado_at)}`
          : "Sin fecha de comprobación del listado en origen."}
      </p>
      {haySinPublicar && (
        <p className="text-tf-meta text-muted-foreground">
          PLACSP ha anunciado estos documentos, pero todavía no ha publicado el pliego: hasta que lo haga, sus enlaces
          dan error.
        </p>
      )}
      <ul className="space-y-2">
        {items.map((doc) => {
          const sinPublicar = doc.sin_publicar;
          const caducado = !sinPublicar && doc.status === "error";
          // PDF escaneado sin capa de texto: el enlace abre bien, pero la ficha
          // y el asistente no han podido leerlo (falta OCR).
          const escaneado = !sinPublicar && doc.status === "sin_texto";
          const apagado = sinPublicar || caducado;
          const enlace = sinPublicar ? null : urlHttp(doc.uri);
          return (
            <li key={doc.id} className="flex items-start gap-2">
              <FileText
                aria-hidden="true"
                className={cn(
                  "mt-0.5 h-4 w-4 shrink-0",
                  apagado ? "text-muted-foreground/60" : "text-muted-foreground",
                )}
              />
              <div className="min-w-0 flex-1">
                {!enlace ? (
                  <span className="text-tf-body text-muted-foreground break-all">
                    {doc.filename ?? etiquetaTipo(doc)}
                  </span>
                ) : (
                  <a
                    href={enlace}
                    target="_blank"
                    rel="noopener noreferrer"
                    className={cn(
                      "text-tf-body inline-flex items-center gap-1 break-all hover:underline",
                      caducado ? "text-muted-foreground" : "text-primary",
                    )}
                  >
                    {doc.filename ?? etiquetaTipo(doc)}
                    <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
                    <AvisoPestanaNueva />
                  </a>
                )}
                <p className="text-tf-meta text-muted-foreground">
                  {nuevos.has(doc.id) && (
                    <Badge variant="default" size="sm" className="mr-1.5">
                      Nuevo
                    </Badge>
                  )}
                  {etiquetaTipo(doc)}
                  {doc.size_bytes != null && ` · ${formatTamano(doc.size_bytes)}`}
                  {doc.comprobado_at && ` · archivo comprobado el ${formatDateTime(doc.comprobado_at)}`}
                  {sinPublicar && " · sin publicar todavía"}
                  {caducado && " · el enlace original puede haber caducado"}
                  {escaneado && " · escaneado sin texto: la ficha no lo ha podido leer"}
                </p>
              </div>
            </li>
          );
        })}
      </ul>
      {/* Puede estar entre los adicionales: se dice que no lo identificamos, no que falte. */}
      {faltan.length > 0 && (
        <p className="text-tf-meta text-muted-foreground">
          Sin identificar entre los documentos: {faltan.map((tipo) => TIPO_LABELS[tipo]).join(" y ")}.
        </p>
      )}
      {fichaUrl && (
        <EnlaceFicha href={fichaUrl}>
          {/* Sin nada publicado todavía, «ver todos» prometería unos pliegos
              que la ficha de la plataforma tampoco tiene. */}
          {items.every((doc) => doc.sin_publicar) ? textosFicha(fichaUrl).ver : textosFicha(fichaUrl).verTodos}
        </EnlaceFicha>
      )}
      <VersionesRetiradas documentos={retirados} />
    </div>
  );
}

/** Lo que la plataforma de origen dejó de listar: una versión sustituida por
 *  una rectificación, o un adjunto que retiró. Se conserva para el historial
 *  —y para que una ficha hecha antes de la baja siga encontrando su cita—,
 *  pero ni la ficha ni el asistente lo leen ya: va plegado y sin el color de
 *  la acción, con la fecha en que dejó de estar publicado. */
function VersionesRetiradas({ documentos }: { documentos: DocumentoSummary[] }) {
  if (documentos.length === 0) return null;
  return (
    <details className="text-tf-meta">
      <summary className="text-muted-foreground hover:text-foreground w-fit cursor-pointer rounded-sm select-none">
        {documentos.length === 1 ? "1 versión retirada" : `${documentos.length} versiones retiradas`}
      </summary>
      <p className="text-muted-foreground mt-1.5">
        {documentos.length === 1
          ? "La plataforma de origen ya no lo publica. No se usa en la ficha ni en el asistente."
          : "La plataforma de origen ya no los publica. No se usan en la ficha ni en el asistente."}
      </p>
      <ul className="mt-2 space-y-2">
        {documentos.map((doc) => {
          const enlace = urlHttp(doc.uri);
          const nombre = doc.filename ?? etiquetaTipo(doc);
          return (
            <li key={doc.id} className="flex items-start gap-2">
              <FileText aria-hidden="true" className="text-muted-foreground/60 mt-0.5 h-4 w-4 shrink-0" />
              <div className="min-w-0 flex-1">
                {enlace ? (
                  <a
                    href={enlace}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-tf-body text-muted-foreground inline-flex items-center gap-1 break-all hover:underline"
                  >
                    {nombre}
                    <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
                    <AvisoPestanaNueva />
                  </a>
                ) : (
                  <span className="text-tf-body text-muted-foreground break-all">{nombre}</span>
                )}
                <p className="text-muted-foreground">
                  {etiquetaTipo(doc)} · retirado el {formatDate(doc.retirado_at)}
                </p>
              </div>
            </li>
          );
        })}
      </ul>
    </details>
  );
}
