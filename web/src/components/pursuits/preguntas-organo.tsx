"use client";

/**
 * CU-48 — preguntas al órgano: lo que el pliego y el anuncio se contradicen, lo
 * que el equipo anota, y qué se envió y qué contestaron.
 *
 * Aquí no se envía nada: la persona copia el texto y lo presenta en la
 * plataforma del órgano, y luego anota el día. Las propuestas y sus citas
 * vienen resueltas de la API; el componente no compara nada (ADR-014).
 */
import * as React from "react";
import { Copy, Download, ExternalLink } from "lucide-react";
import { Panel, PanelError, PanelLoading, PanelTitle, ROTULO_DATO } from "@/components/console/panel";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { PreguntaFila } from "@/components/pursuits/pregunta-organo";
import { PlazoPreguntas, PropuestasPreguntas, type VerPagina } from "@/components/pursuits/preguntas-organo-propuestas";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { Button, buttonVariants } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";
import { usePuedeEscribir } from "@/hooks/use-organization";
import {
  textoDeBorradores,
  useCambiarPregunta,
  useCrearPregunta,
  usePreguntasOrgano,
  type PreguntasOrgano,
} from "@/hooks/use-preguntas-organo";
import { useFactSheetDocumentos } from "@/hooks/use-tender-fact-sheet";
import type { EvidenceRef } from "@/lib/api-types";
import { guardarFichero } from "@/lib/export";
import { copiarAlPortapapeles } from "@/lib/portapapeles";
import { toast } from "@/lib/toast";
import { urlHttp } from "@/lib/url-http";
import { cn } from "@/lib/utils";

function NuevaPregunta({
  guardando,
  onAnotar,
}: {
  guardando: boolean;
  onAnotar: (texto: string, limpiar: () => void) => void;
}) {
  const id = React.useId();
  const [texto, setTexto] = React.useState("");
  return (
    <form
      className="max-w-[75ch] space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (texto.trim() && !guardando) onAnotar(texto, () => setTexto(""));
      }}
    >
      <Field label="Anotar una duda" htmlFor={id}>
        <Textarea
          id={id}
          rows={2}
          maxLength={4000}
          placeholder="¿Qué necesitas que aclare el órgano?"
          value={texto}
          onChange={(event) => setTexto(event.target.value)}
        />
      </Field>
      <Button type="submit" size="sm" variant="outline" disabled={!texto.trim() || guardando}>
        Anotar
      </Button>
    </form>
  );
}

/** Lo que hace falta para presentarlas fuera: el texto y el sitio. */
function ParaEnviar({ datos }: { datos: PreguntasOrgano }) {
  const texto = textoDeBorradores(datos.preguntas ?? []);
  const enlace = urlHttp(datos.enlace_oficial);
  if (!texto) return null;
  return (
    <div className="space-y-2">
      <p className="text-tf-meta text-muted-foreground max-w-[75ch]">
        Las preguntas las envías tú en la plataforma del órgano. Copia los borradores, preséntalos allí y anota aquí el
        día.
      </p>
      <div className="flex flex-wrap items-center gap-1.5">
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => void copiarAlPortapapeles(texto, "Borradores copiados")}
        >
          <Copy aria-hidden="true" />
          Copiar los borradores
        </Button>
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() =>
            guardarFichero("preguntas-al-organo.txt", new Blob([texto], { type: "text/plain;charset=utf-8" }))
          }
        >
          <Download aria-hidden="true" />
          Descargar en texto
        </Button>
        {enlace ? (
          <a
            href={enlace}
            target="_blank"
            rel="noopener noreferrer"
            className={buttonVariants({ variant: "ghost", size: "sm" })}
          >
            Abrir el expediente publicado
            <ExternalLink aria-hidden="true" />
            <AvisoPestanaNueva />
          </a>
        ) : null}
      </div>
    </div>
  );
}

export function PreguntasOrganoPanel({ pursuitId, licitacionId }: { pursuitId: number; licitacionId: string }) {
  const { data: datos, isPending, error, refetch } = usePreguntasOrgano(pursuitId);
  const documentos = useFactSheetDocumentos(licitacionId).data?.items ?? [];
  const crear = useCrearPregunta(pursuitId);
  const cambiar = useCambiarPregunta(pursuitId);
  const puedeEscribir = usePuedeEscribir();
  const [pagina, setPagina] = React.useState<{ cita: EvidenceRef; documento: string } | null>(null);
  const tituloId = React.useId();

  if (isPending) {
    return (
      <Panel>
        <PanelLoading height={160} />
      </Panel>
    );
  }
  if (error || !datos) {
    return (
      <Panel>
        <PanelTitle as="h2" title="Preguntas al órgano" />
        <PanelError
          variant="inline"
          title="No se pudieron cargar las preguntas"
          error={error}
          onRetry={() => void refetch()}
        />
      </Panel>
    );
  }

  const guardando = crear.isPending || cambiar.isPending;
  const verPagina: VerPagina = (cita, documento) => setPagina({ cita, documento });
  const preguntas = datos.preguntas ?? [];
  const vivas = preguntas.filter((pregunta) => pregunta.estado !== "descartada");
  const descartadas = preguntas.filter((pregunta) => pregunta.estado === "descartada");
  const filas = (lista: typeof preguntas) => (
    <ul className="divide-divider divide-y">
      {lista.map((pregunta) => (
        <PreguntaFila
          key={pregunta.clave}
          pregunta={pregunta}
          documentos={documentos}
          puedeEscribir={puedeEscribir}
          guardando={guardando}
          onVerPagina={verPagina}
          onCambiar={(cambios, alTerminar) =>
            cambiar.mutate({ clave: pregunta.clave, cambios }, { onSuccess: alTerminar })
          }
        />
      ))}
    </ul>
  );

  return (
    <Panel aria-labelledby={tituloId}>
      <PanelTitle
        as="h2"
        id={tituloId}
        title="Preguntas al órgano"
        hint="Lo que hay que aclarar antes de presentar la oferta"
      />
      <div className="space-y-5">
        <PlazoPreguntas datos={datos} onVerPagina={verPagina} />
        <PropuestasPreguntas
          datos={datos}
          puedeEscribir={puedeEscribir}
          guardando={guardando}
          onVerPagina={verPagina}
          onDecidir={(clave, descartar) =>
            crear.mutate(
              { propuesta: clave, descartar },
              { onSuccess: () => toast.success(descartar ? "Propuesta descartada" : "Añadida como borrador") },
            )
          }
        />
        {vivas.length > 0 ? (
          <section aria-label="Preguntas del equipo">
            <h4 className={cn("mb-1.5", ROTULO_DATO)}>Preguntas del equipo</h4>
            {filas(vivas)}
          </section>
        ) : (
          <p className="text-tf-meta text-muted-foreground">El equipo no ha anotado ninguna pregunta.</p>
        )}
        <ParaEnviar datos={datos} />
        {puedeEscribir ? (
          <NuevaPregunta
            guardando={guardando}
            onAnotar={(texto, limpiar) => crear.mutate({ texto }, { onSuccess: limpiar })}
          />
        ) : null}
        {descartadas.length > 0 ? (
          <details>
            <summary className="text-tf-meta text-muted-foreground hover:text-foreground w-fit cursor-pointer rounded-sm select-none">
              Descartadas ({descartadas.length})
            </summary>
            <div className="mt-3">{filas(descartadas)}</div>
          </details>
        ) : null}
      </div>
      {pagina ? (
        <PaginaPliegoDialog
          licitacionId={licitacionId}
          cita={pagina.cita}
          nombreDocumento={pagina.documento}
          onClose={() => setPagina(null)}
        />
      ) : null}
    </Panel>
  );
}
