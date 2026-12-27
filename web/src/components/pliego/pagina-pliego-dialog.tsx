"use client";

import * as React from "react";
import { ChevronLeft, ChevronRight, ExternalLink } from "lucide-react";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { Aviso, PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { usePaginaDocumento } from "@/hooks/use-pagina-documento";
import type { EvidenceRef } from "@/lib/api-types";
import { ApiError } from "@/lib/api-client";
import { registrarEvento } from "@/lib/analytics";
import { espacioActual } from "@/lib/espacio-actual";
import { urlHttp } from "@/lib/url-http";

/**
 * F2.5 — visor de página del pliego con la cita resaltada.
 *
 * Sin binario: es el texto extraído de la página (`documento_pages`), con el
 * fragmento marcado por los offsets que la API ya devuelve **relativos a esta
 * página**. El PDF real llega con el almacén de objetos (v2 S8.1); mientras,
 * el enlace al documento original da salida al portal de la fuente.
 */

/** Por qué no se marcó la cita, en palabras de quien la está leyendo. */
const MOTIVOS_SIN_RESALTADO: Record<string, string> = {
  sin_offsets: "La cita no guarda su posición en el documento.",
  offsets_invertidos: "La posición guardada de la cita es incoherente.",
  offsets_fuera_de_rango: "La posición guardada de la cita no cae en esta página.",
};

/**
 * Parte el texto en antes / cita / después. `null` si los índices no sirven:
 * la página se enseña entera antes que marcar el trozo equivocado.
 */
export function trocearResaltado(
  texto: string,
  inicio: number | null | undefined,
  fin: number | null | undefined,
): { antes: string; cita: string; despues: string } | null {
  if (inicio == null || fin == null || inicio < 0 || fin <= inicio || fin > texto.length) {
    return null;
  }
  return { antes: texto.slice(0, inicio), cita: texto.slice(inicio, fin), despues: texto.slice(fin) };
}

export function PaginaPliegoDialog({
  licitacionId,
  cita,
  nombreDocumento,
  onClose,
}: {
  licitacionId: string;
  /** La cita a abrir; `null` = diálogo cerrado. */
  cita: EvidenceRef | null;
  nombreDocumento?: string | null;
  onClose: () => void;
}) {
  const [pagina, setPagina] = React.useState(cita?.page_number ?? 1);
  // Al abrir otra cita se vuelve a su página. Derivado durante el render, como
  // hace el inspector al cambiar de licitación, en vez de con un efecto.
  const [citaPrevia, setCitaPrevia] = React.useState(cita);
  if (citaPrevia !== cita) {
    setCitaPrevia(cita);
    if (cita) setPagina(cita.page_number);
  }

  // F2.5 — se abrió una cita. Una vez por cita abierta, no por página
  // recorrida: navegar dentro del documento es leer la misma evidencia. Va en
  // `espacio_abierto` con su propio origen porque abrir una cita no es una
  // navegación del rail ni del conmutador.
  React.useEffect(() => {
    if (cita == null) return;
    registrarEvento("espacio_abierto", {
      espacio: espacioActual(),
      origen: "cita",
      evidencia_abierta: "si",
    });
  }, [cita]);

  const enPaginaDeLaCita = cita != null && pagina === cita.page_number;
  const consulta = usePaginaDocumento(
    licitacionId,
    cita
      ? {
          documentoId: cita.documento_id,
          pagina,
          inicio: enPaginaDeLaCita ? cita.start_offset : null,
          fin: enPaginaDeLaCita ? cita.end_offset : null,
        }
      : null,
  );
  const data = consulta.data;
  const trozos = data && enPaginaDeLaCita
    ? trocearResaltado(data.texto, data.resaltado_inicio, data.resaltado_fin)
    : null;

  // El fragmento marcado se trae a la vista: en una página de 4.000 caracteres
  // la cita puede estar al final, y abrir el visor arriba obligaría a buscarla.
  const marca = React.useRef<HTMLElement>(null);
  React.useEffect(() => {
    marca.current?.scrollIntoView({ block: "center" });
  }, [trozos?.cita, data?.page_number]);

  // El aviso solo cuando se pidió resaltar algo: una cita sin `quote` es un
  // enlace a la página (las cifras del acta), y ahí no falta ningún resaltado.
  const pideResaltado = Boolean(cita?.quote);
  const sinResaltado =
    pideResaltado && enPaginaDeLaCita && data && !trozos
      ? (MOTIVOS_SIN_RESALTADO[data.resaltado_omitido ?? "sin_offsets"] ??
        "No se pudo situar la cita en esta página.")
      : null;
  const nombre = data?.filename ?? nombreDocumento ?? (cita ? `Documento ${cita.documento_id}` : "");
  const total = data?.total_paginas ?? null;
  const noExiste = consulta.error instanceof ApiError && consulta.error.status === 404;

  return (
    <Dialog open={cita != null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="flex max-h-[90vh] w-[min(48rem,calc(100vw-2rem))] flex-col gap-3 p-5">
        <div className="pr-8">
          <DialogTitle>
            {nombre} · página {pagina}
            {total != null && ` de ${total}`}
          </DialogTitle>
          <DialogDescription className="mt-1 text-tf-meta">
            Texto extraído de la página del documento
            {trozos ? ", con la cita resaltada." : "."}
          </DialogDescription>
        </div>

        {sinResaltado && (
          <Aviso tone="warning">{sinResaltado} Se muestra la página completa sin resaltar.</Aviso>
        )}

        <div
          // Sin `tabIndex`: jsx-a11y lo prohíbe en un elemento no interactivo,
          // y los navegadores actuales ya hacen enfocable con teclado una
          // región con scroll que no contiene nada enfocable.
          className="min-h-40 flex-1 overflow-y-auto rounded-md border border-divider bg-background p-3 text-tf-body leading-relaxed whitespace-pre-wrap"
        >
          {consulta.isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-5/6" />
              <Skeleton className="h-4 w-2/3" />
            </div>
          ) : noExiste ? (
            <p className="text-muted-foreground">No hay texto extraído para esta página.</p>
          ) : consulta.error ? (
            <PanelError
              variant="inline"
              className="whitespace-normal py-0"
              title="No se pudo cargar la página"
              error={consulta.error}
              onRetry={() => void consulta.refetch()}
            />
          ) : data ? (
            trozos ? (
              <>
                {trozos.antes}
                <mark ref={marca} className="rounded-sm bg-primary-soft px-0.5 text-foreground">
                  {trozos.cita}
                </mark>
                {trozos.despues}
              </>
            ) : (
              data.texto || <span className="text-muted-foreground">Página sin texto.</span>
            )
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="outline"
            disabled={pagina <= 1}
            onClick={() => setPagina((p) => Math.max(1, p - 1))}
          >
            <ChevronLeft aria-hidden="true" />
            Página anterior
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={total == null || pagina >= total}
            onClick={() => setPagina((p) => p + 1)}
          >
            Página siguiente
            <ChevronRight aria-hidden="true" />
          </Button>
          {!enPaginaDeLaCita && cita && (
            <Button size="sm" variant="ghost" onClick={() => setPagina(cita.page_number)}>
              Volver a la cita
            </Button>
          )}
          <div className="flex-1" />
          {data?.uri && urlHttp(data.uri) && (
            <a
              href={`${data.uri}#page=${pagina}`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-tf-meta font-medium text-primary hover:underline"
            >
              Abrir el documento original
              <ExternalLink className="h-3 w-3" aria-hidden="true" />
              <AvisoPestanaNueva />
            </a>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
