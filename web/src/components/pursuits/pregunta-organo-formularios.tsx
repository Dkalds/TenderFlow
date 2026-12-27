"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";
import { Field, ariaDeField } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import type { CambiosPregunta, PreguntaOrgano } from "@/hooks/use-preguntas-organo";
import type { DocumentosResult } from "@/lib/api-types";
import { diaISO, formatDate } from "@/lib/utils";

interface FormularioProps {
  pregunta: PreguntaOrgano;
  guardando: boolean;
  onCancelar: () => void;
  onGuardar: (cambios: CambiosPregunta) => void;
}

const MAX_TEXTO = 4000;
const SIN_DOCUMENTO = "ninguno";

function Formulario({
  children,
  valido,
  guardando,
  guardar,
  onCancelar,
  onEnviar,
}: {
  children: React.ReactNode;
  valido: boolean;
  guardando: boolean;
  guardar: string;
  onCancelar: () => void;
  onEnviar: () => void;
}) {
  // Lo abre un botón que desaparece: el foco pasa a su primer campo.
  const form = React.useRef<HTMLFormElement>(null);
  React.useEffect(() => {
    form.current?.querySelector<HTMLElement>("textarea, input")?.focus();
  }, []);
  return (
    <form
      ref={form}
      className="mt-2 max-w-[75ch] space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (valido && !guardando) onEnviar();
      }}
    >
      {children}
      <div className="flex flex-wrap gap-1.5">
        <Button type="submit" size="sm" disabled={!valido || guardando}>
          {guardar}
        </Button>
        <Button type="button" size="sm" variant="ghost" disabled={guardando} onClick={onCancelar}>
          Cancelar
        </Button>
      </div>
    </form>
  );
}

export function FormularioTexto({ pregunta, guardando, onCancelar, onGuardar }: FormularioProps) {
  const id = React.useId();
  const [texto, setTexto] = React.useState(pregunta.texto);
  return (
    <Formulario
      valido={texto.trim() !== ""}
      guardando={guardando}
      guardar="Guardar"
      onCancelar={onCancelar}
      onEnviar={() => onGuardar({ texto })}
    >
      <Field label="Pregunta" htmlFor={id}>
        <Textarea
          id={id}
          rows={4}
          maxLength={MAX_TEXTO}
          value={texto}
          onChange={(event) => setTexto(event.target.value)}
        />
      </Field>
    </Formulario>
  );
}

export function FormularioEnvio({ pregunta, guardando, onCancelar, onGuardar }: FormularioProps) {
  const id = React.useId();
  const hoy = diaISO();
  const [dia, setDia] = React.useState(pregunta.enviada_el ?? hoy);
  const futura = dia > hoy;
  return (
    <Formulario
      valido={dia !== "" && !futura}
      guardando={guardando}
      guardar="Guardar envío"
      onCancelar={onCancelar}
      onEnviar={() => onGuardar({ estado: "enviada", enviada_el: dia })}
    >
      <Field
        label="Enviada el"
        htmlFor={id}
        hint="Anota el día en que la enviaste en la plataforma del órgano. Desde aquí no se envía nada."
        error={futura ? "La fecha no puede ser posterior a hoy." : null}
      >
        <Input
          id={id}
          type="date"
          max={hoy}
          value={dia}
          className="sm:w-48"
          onChange={(event) => setDia(event.target.value)}
        />
      </Field>
    </Formulario>
  );
}

export function FormularioRespuesta({
  pregunta,
  documentos,
  guardando,
  onCancelar,
  onGuardar,
}: FormularioProps & { documentos: readonly DocumentosResult["items"][number][] }) {
  const id = React.useId();
  const hoy = diaISO();
  const [respuesta, setRespuesta] = React.useState(pregunta.respuesta ?? "");
  const [dia, setDia] = React.useState(pregunta.respondida_el ?? hoy);
  const [documento, setDocumento] = React.useState(
    pregunta.documento_id == null ? SIN_DOCUMENTO : String(pregunta.documento_id),
  );
  // El más nuevo primero: si contestaron con un documento, suele ser ese.
  const recientes = [...documentos].sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""));
  const errorFecha =
    dia > hoy
      ? "La fecha no puede ser posterior a hoy."
      : pregunta.enviada_el && dia !== "" && dia < pregunta.enviada_el
        ? "La respuesta no puede ser anterior al envío."
        : null;
  const hayRespuesta = respuesta.trim() !== "" || documento !== SIN_DOCUMENTO;
  const idDocumento = `${id}-documento`;
  return (
    <Formulario
      valido={dia !== "" && !errorFecha && hayRespuesta}
      guardando={guardando}
      guardar="Guardar respuesta"
      onCancelar={onCancelar}
      onEnviar={() =>
        onGuardar({
          estado: "respondida",
          respuesta: respuesta.trim() || null,
          respondida_el: dia,
          documento_id: documento === SIN_DOCUMENTO ? null : Number(documento),
        })
      }
    >
      <Field
        label="Qué ha contestado el órgano"
        htmlFor={`${id}-respuesta`}
        hint="Escríbelo, enlaza el documento en el que contesta, o las dos cosas."
      >
        <Textarea
          id={`${id}-respuesta`}
          rows={3}
          maxLength={MAX_TEXTO}
          value={respuesta}
          onChange={(event) => setRespuesta(event.target.value)}
        />
      </Field>
      <div className="grid gap-3 sm:grid-cols-[12rem_minmax(0,1fr)]">
        <Field label="Respondida el" htmlFor={`${id}-dia`} error={errorFecha}>
          <Input
            id={`${id}-dia`}
            type="date"
            max={hoy}
            value={dia}
            onChange={(event) => setDia(event.target.value)}
          />
        </Field>
        <Field label="Documento del expediente" htmlFor={idDocumento}>
          <Select value={documento} onValueChange={setDocumento}>
            <SelectTrigger id={idDocumento} className="min-w-0" {...ariaDeField(idDocumento, {})}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={SIN_DOCUMENTO}>Ninguno</SelectItem>
              {recientes.map((doc) => (
                <SelectItem key={doc.id} value={String(doc.id)}>
                  {doc.filename ?? `Documento ${doc.id}`}
                  {doc.created_at ? ` · ${formatDate(doc.created_at)}` : ""}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
      </div>
    </Formulario>
  );
}
