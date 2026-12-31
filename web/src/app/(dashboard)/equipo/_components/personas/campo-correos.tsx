"use client";

import * as React from "react";
import { AYUDA_CAMPO, Field } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";
import type { ResultadoInvitar } from "../../_hooks/use-invitations";
import type { CorreosLeidos } from "../../_lib/correos";

/** Donde se pegan los correos a invitar: dice cuáles están mal, cuáles ya están dentro y cuáles no salieron. */
export function CampoCorreos({
  id,
  etiqueta,
  ayuda,
  texto,
  leidos: { correos, malEscritos, dentro },
  revisar,
  enviando,
  fallos,
  onTexto,
  ref,
}: {
  id: string;
  etiqueta: string;
  ayuda: string;
  texto: string;
  leidos: CorreosLeidos;
  /** Ya se intentó enviar: lo que esté a medias es un error y no alguien escribiendo. */
  revisar: boolean;
  enviando: boolean;
  fallos: ResultadoInvitar["fallos"];
  onTexto: (texto: string) => void;
  ref?: React.Ref<HTMLTextAreaElement>;
}) {
  const acabado = revisar || !/[^\s,;]$/.test(texto);
  return (
    <div className="space-y-3">
      <Field
        label={etiqueta}
        htmlFor={id}
        hint={ayuda}
        error={
          !acabado
            ? null
            : malEscritos.length
              ? `Revisa ${malEscritos.join(", ")}.`
              : revisar && !correos.length && !dentro.length
                ? "Escribe un correo completo, como elena@ejemplo.es."
                : null
        }
      >
        <Textarea
          ref={ref}
          id={id}
          rows={3}
          value={texto}
          readOnly={enviando}
          onChange={(evento) => onTexto(evento.target.value)}
          placeholder="elena@ejemplo.es, luis@ejemplo.es"
        />
      </Field>
      {/* Igual para todos: decir si una dirección en concreto tiene acceso dejaría sondear qué empresas son clientes. */}
      <p className={AYUDA_CAMPO}>
        Con un correo de empresa, lo normal es que cada persona pueda crear su cuenta con la invitación. Si invitas a
        varias el mismo día, alguna puede tener que esperar: si al entrar le dice que no tiene acceso a Outvey, puede
        pedirlo desde la portada con ese mismo correo.
      </p>
      {dentro.length ? (
        <p role="status" className="text-tf-body wrap-anywhere">
          {dentro.length === 1
            ? `${dentro[0]} ya está en el equipo: se queda como está.`
            : `${dentro.join(", ")} ya están en el equipo: se quedan como están.`}
        </p>
      ) : null}
      {fallos.length ? (
        <ul role="alert" className="text-tf-body text-destructive space-y-1">
          {fallos.map(({ correo, motivo }) => (
            <li key={correo}>
              {correo}: {motivo}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
