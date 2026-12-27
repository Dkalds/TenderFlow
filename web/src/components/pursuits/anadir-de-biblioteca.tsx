"use client";

/**
 * Lista de la biblioteca de la organización dentro de los adjuntos de una
 * oportunidad (CU-45). Añadir copia el documento: si luego se borra de la
 * biblioteca, el adjunto sigue.
 */
import * as React from "react";
import { EnlaceIr, PanelEmpty, PanelError, PanelLoading, SectionTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAdjuntarDeBiblioteca, useBiblioteca } from "@/hooks/use-biblioteca";
import { useActiveOrganizationId } from "@/hooks/use-organization";
import type { Adjunto } from "@/lib/adjuntos";
import { TIPO_BIBLIOTECA_LABELS, type DocumentoBiblioteca } from "@/lib/biblioteca";
import { toast } from "@/lib/toast";
import { estadoDeVigencia } from "@/lib/vigencia";

const EQUIPO = "/equipo?tab=organizacion";
/** Desde aquí, buscar a ojo cansa. */
const CON_BUSCADOR = 8;

export function AnadirDeBiblioteca({
  id,
  pursuitId,
  adjuntos,
}: {
  id: string;
  pursuitId: number;
  /** Los que ya tiene la oportunidad: de ellos se sabe por su huella. */
  adjuntos: Adjunto[];
}) {
  const biblioteca = useBiblioteca(useActiveOrganizationId());
  const [busqueda, setBusqueda] = React.useState("");
  const documentos = biblioteca.data ?? [];
  const termino = busqueda.trim().toLowerCase();
  const visibles = documentos.filter((documento) =>
    `${documento.titulo} ${documento.filename}`.toLowerCase().includes(termino),
  );
  const presentes = new Set(adjuntos.map((adjunto) => adjunto.sha256));

  return (
    <section id={id} aria-labelledby={`${id}-titulo`} className="mb-3 rounded-md border border-divider p-3">
      <SectionTitle id={`${id}-titulo`} hint="Se añade una copia">
        Biblioteca de documentos
      </SectionTitle>
      {biblioteca.isPending ? (
        <PanelLoading height={96} />
      ) : biblioteca.error ? (
        <PanelError
          variant="inline"
          title="No se pudo cargar la biblioteca"
          error={biblioteca.error}
          onRetry={() => void biblioteca.refetch()}
        />
      ) : documentos.length === 0 ? (
        <PanelEmpty
          size="sm"
          title="La biblioteca está vacía"
          hint="Guarda en Equipo los certificados y currículos que repites y añádelos aquí sin volver a buscarlos."
          action={<EnlaceIr href={EQUIPO}>Ir a la biblioteca</EnlaceIr>}
        />
      ) : (
        <>
          {documentos.length > CON_BUSCADOR && (
            <Input
              type="search"
              value={busqueda}
              onChange={(evento) => setBusqueda(evento.target.value)}
              aria-label="Buscar en la biblioteca"
              placeholder="Buscar por título o fichero"
              className="mb-2 h-8"
            />
          )}
          {visibles.length === 0 ? (
            <PanelEmpty size="sm" title="Ningún documento con ese nombre" />
          ) : (
            <ul className="max-h-80 divide-y divide-divider overflow-y-auto" aria-label="Documentos de la biblioteca">
              {visibles.map((documento) => (
                <li key={documento.id} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 py-2">
                  <div className="min-w-0 flex-1 basis-48">
                    <p className="break-words text-tf-body font-medium">{documento.titulo}</p>
                    <p className="text-tf-meta text-muted-foreground">{TIPO_BIBLIOTECA_LABELS[documento.tipo]}</p>
                  </div>
                  <UsarDocumento
                    pursuitId={pursuitId}
                    documento={documento}
                    yaEsta={presentes.has(documento.sha256)}
                  />
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}

/** Vigencia del documento y el botón que lo copia a la oportunidad. */
export function UsarDocumento({
  pursuitId,
  documento,
  yaEsta,
}: {
  pursuitId: number;
  documento: DocumentoBiblioteca;
  yaEsta: boolean;
}) {
  const adjuntar = useAdjuntarDeBiblioteca(pursuitId);
  const { texto, tono } = estadoDeVigencia(documento);
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
      <Badge variant={tono} size="sm">
        {texto}
      </Badge>
      {yaEsta ? (
        <span className="text-tf-meta text-muted-foreground">Ya está en los adjuntos</span>
      ) : (
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={adjuntar.isPending}
          aria-label={`Añadir ${documento.titulo} a los adjuntos`}
          onClick={() =>
            adjuntar.mutate(documento.id, {
              onSuccess: () => toast.success(`«${documento.titulo}» añadido a los adjuntos`),
            })
          }
        >
          {adjuntar.isPending ? "Añadiendo…" : "Añadir"}
        </Button>
      )}
    </div>
  );
}
