"use client";

import * as React from "react";
import { Copy, ExternalLink } from "lucide-react";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  FormularioEnvio,
  FormularioRespuesta,
  FormularioTexto,
} from "@/components/pursuits/pregunta-organo-formularios";
import type { CambiosPregunta, CitaDuda, PreguntaOrgano } from "@/hooks/use-preguntas-organo";
import type { DocumentosResult, EvidenceRef } from "@/lib/api-types";
import { copiarAlPortapapeles } from "@/lib/portapapeles";
import { urlHttp } from "@/lib/url-http";
import { formatDate } from "@/lib/utils";

export type DocumentoExpediente = DocumentosResult["items"][number];

const ESTADO: Record<PreguntaOrgano["estado"], { rotulo: string; tono: BadgeProps["variant"] }> = {
  borrador: { rotulo: "Borrador", tono: "neutral" },
  enviada: { rotulo: "Enviada", tono: "info" },
  respondida: { rotulo: "Respondida", tono: "success" },
  descartada: { rotulo: "Descartada", tono: "outline" },
};

/** Las fechas junto al estado, que ya dice «Enviada» o «Respondida». */
function fechasDe({ enviada_el, respondida_el, creada_en }: PreguntaOrgano): string {
  if (respondida_el) {
    return `el ${formatDate(respondida_el)}${enviada_el ? ` · enviada el ${formatDate(enviada_el)}` : ""}`;
  }
  return enviada_el ? `el ${formatDate(enviada_el)}` : `anotada el ${formatDate(creada_en)}`;
}

/** Las partes que no cuadran, cada una con su fuente y, si la hay, su página. */
export function CitasDuda({
  citas,
  onVerPagina,
}: {
  citas: readonly CitaDuda[];
  onVerPagina: (cita: EvidenceRef, documento: string) => void;
}) {
  return (
    <ul className="space-y-1.5">
      {citas.map((cita, i) => {
        const evidencia = cita.evidencia;
        return (
          <li key={i} className="text-tf-meta break-words">
            <span className="font-medium">{cita.fuente}</span>
            {evidencia ? (
              <>
                {" · "}
                <button
                  type="button"
                  className="rounded-sm text-primary underline-offset-4 hover:underline"
                  onClick={() => onVerPagina(evidencia, cita.fuente)}
                >
                  página {evidencia.page_number}
                </button>
              </>
            ) : null}
            <span className="block max-w-[75ch] text-muted-foreground">
              {evidencia ? `«${cita.texto}»` : cita.texto}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function Respuesta({ pregunta, documentos }: { pregunta: PreguntaOrgano; documentos: readonly DocumentoExpediente[] }) {
  if (!pregunta.respuesta && pregunta.documento_id == null) return null;
  const documento = documentos.find((doc) => doc.id === pregunta.documento_id);
  const enlace = urlHttp(documento?.uri);
  const nombre = documento?.filename ?? "Documento del expediente";
  return (
    <div className="mt-2 max-w-[75ch] rounded-md bg-muted/50 px-3 py-2">
      <p className="text-tf-micro font-medium text-muted-foreground">Respuesta del órgano</p>
      {pregunta.respuesta ? (
        <p className="mt-0.5 text-tf-body break-words whitespace-pre-line">{pregunta.respuesta}</p>
      ) : null}
      {pregunta.documento_id != null ? (
        <p className="mt-0.5 text-tf-meta break-words">
          {enlace ? (
            <a
              href={enlace}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-primary underline-offset-4 hover:underline"
            >
              {nombre}
              <ExternalLink className="size-3 flex-none" aria-hidden="true" />
              <AvisoPestanaNueva />
            </a>
          ) : (
            nombre
          )}
        </p>
      ) : null}
    </div>
  );
}

type Modo = "ver" | "texto" | "envio" | "respuesta";

export function PreguntaFila({
  pregunta,
  documentos,
  puedeEscribir,
  guardando,
  onCambiar,
  onVerPagina,
}: {
  pregunta: PreguntaOrgano;
  documentos: readonly DocumentoExpediente[];
  puedeEscribir: boolean;
  guardando: boolean;
  /** Guarda y llama a `alTerminar` solo si salió bien: con error, el formulario sigue abierto. */
  onCambiar: (cambios: CambiosPregunta, alTerminar?: () => void) => void;
  onVerPagina: (cita: EvidenceRef, documento: string) => void;
}) {
  const [modo, setModo] = React.useState<Modo>("ver");
  const fila = React.useRef<HTMLLIElement>(null);
  const { estado } = pregunta;
  const citas = pregunta.citas ?? [];
  // Al cerrar un formulario su botón desaparece: el foco vuelve a la fila.
  const cerrar = () => {
    setModo("ver");
    fila.current?.focus();
  };
  const formulario = { guardando, onCancelar: cerrar, onGuardar: (c: CambiosPregunta) => onCambiar(c, cerrar) };
  const accion = (rotulo: string, hacer: () => void, variant: "outline" | "ghost" = "ghost") => (
    <Button type="button" size="sm" variant={variant} disabled={guardando} onClick={hacer}>
      {rotulo}
    </Button>
  );

  return (
    <li ref={fila} tabIndex={-1} className="py-3 outline-none first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <Badge size="sm" variant={ESTADO[estado].tono}>
          {ESTADO[estado].rotulo}
        </Badge>
        <span className="text-tf-micro text-muted-foreground">
          {fechasDe(pregunta)}
        </span>
      </div>
      {modo === "texto" ? (
        <FormularioTexto pregunta={pregunta} {...formulario} />
      ) : (
        <p className="mt-1 max-w-[75ch] text-tf-body break-words whitespace-pre-line">{pregunta.texto}</p>
      )}
      {citas.length > 0 ? (
        <details className="mt-1 text-tf-meta">
          <summary className="w-fit cursor-pointer rounded-sm text-muted-foreground select-none hover:text-foreground">
            En qué se basa
          </summary>
          <div className="mt-1.5">
            <CitasDuda citas={citas} onVerPagina={onVerPagina} />
          </div>
        </details>
      ) : null}
      {modo !== "respuesta" ? <Respuesta pregunta={pregunta} documentos={documentos} /> : null}
      {modo === "envio" ? <FormularioEnvio pregunta={pregunta} {...formulario} /> : null}
      {modo === "respuesta" ? (
        <FormularioRespuesta pregunta={pregunta} documentos={documentos} {...formulario} />
      ) : null}

      {modo === "ver" ? (
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          {puedeEscribir && estado === "borrador" ? accion("Ya la he enviado", () => setModo("envio"), "outline") : null}
          {puedeEscribir && estado === "enviada"
            ? accion("Registrar respuesta", () => setModo("respuesta"), "outline")
            : null}
          {estado !== "descartada" ? (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => void copiarAlPortapapeles(pregunta.texto, "Pregunta copiada")}
            >
              <Copy aria-hidden="true" />
              Copiar
            </Button>
          ) : null}
          {puedeEscribir && estado === "borrador" ? (
            <>
              {accion("Editar", () => setModo("texto"))}
              {accion("Descartar", () => onCambiar({ estado: "descartada" }))}
            </>
          ) : null}
          {puedeEscribir && estado === "enviada" ? accion("Corregir envío", () => setModo("envio")) : null}
          {puedeEscribir && estado === "respondida"
            ? accion("Corregir respuesta", () => setModo("respuesta"))
            : null}
          {puedeEscribir && (estado === "enviada" || estado === "descartada")
            ? accion("Volver a borrador", () => onCambiar({ estado: "borrador" }))
            : null}
        </div>
      ) : null}
    </li>
  );
}
