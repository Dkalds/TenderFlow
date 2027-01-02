"use client";

/**
 * Alta y corrección de un documento de la biblioteca (CU-45), dentro de la
 * tarjeta. El fichero solo se elige al subir: para cambiarlo se sube otro.
 */

import * as React from "react";
import { AvisoCambiosSinGuardar, type Guardia } from "@/components/aviso-cambios-sin-guardar";
import { Button } from "@/components/ui/button";
import { Field, ariaDeField } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { DatosDocumento } from "@/hooks/use-biblioteca";
import { extensionDe, extensionesAdmitidas, validarFichero, type PoliticaAdjuntos } from "@/lib/adjuntos";
import {
  TIPO_BIBLIOTECA_LABELS,
  TIPOS_BIBLIOTECA,
  type DocumentoBiblioteca,
  type TipoDocumentoBiblioteca,
} from "@/lib/biblioteca";
import { formatTamano } from "@/lib/utils";
import { useOrganizationCapabilities } from "../../_hooks/use-organization-capacidad";

const NINGUNA = "ninguna";

function plegar(nombre: string): string {
  return nombre.trim().toLowerCase().split(/\s+/).join(" ");
}

export type EnvioDocumento = { datos: DatosDocumento; fichero: File | null; contentType: string };

export function FormularioDocumento({
  organizationId,
  politica,
  documento,
  guardando,
  guardia,
  onGuardar,
  onCancelar,
}: {
  organizationId: number;
  /** Tope y tipos admitidos; sin ella no se puede elegir fichero. */
  politica?: PoliticaAdjuntos;
  /** El que se corrige; sin él, es un alta. */
  documento?: DocumentoBiblioteca;
  guardando: boolean;
  /** En un alta: pregunta antes de cerrar la hoja con algo ya puesto. */
  guardia?: Guardia;
  onGuardar: (envio: EnvioDocumento) => void;
  onCancelar: () => void;
}) {
  const id = React.useId();
  const selector = React.useRef<HTMLInputElement>(null);
  const [fichero, setFichero] = React.useState<File | null>(null);
  const [tipo, setTipo] = React.useState<TipoDocumentoBiblioteca>(documento?.tipo ?? "certificado");
  const [titulo, setTitulo] = React.useState(documento?.titulo ?? "");
  const [vigencia, setVigencia] = React.useState(documento?.vigente_hasta ?? "");
  const [enviado, setEnviado] = React.useState(false);
  const declaradas = useOrganizationCapabilities(organizationId).data?.certificaciones ?? [];

  const esAlta = !documento;
  const validacion = fichero && politica ? validarFichero(fichero, politica) : null;
  const errorFichero =
    validacion && !validacion.ok
      ? validacion.motivo
      : enviado && esAlta && !fichero
        ? "Elige el fichero que quieres guardar."
        : null;
  const errorTitulo = enviado && !titulo.trim() ? "Ponle un título para reconocerlo en la oferta." : null;
  const enlazada = declaradas.find((c) => plegar(c.nombre) === plegar(titulo))?.nombre ?? NINGUNA;

  const elegir = (evento: React.ChangeEvent<HTMLInputElement>) => {
    const elegido = evento.target.files?.[0];
    // Se vacía siempre: volver a elegir el mismo tiene que disparar `change`.
    evento.target.value = "";
    if (!elegido) return;
    setFichero(elegido);
    if (!titulo.trim()) {
      const extension = extensionDe(elegido.name);
      setTitulo(extension ? elegido.name.slice(0, -extension.length) : elegido.name);
    }
  };

  const enviar = (evento: React.FormEvent) => {
    evento.preventDefault();
    setEnviado(true);
    if (!titulo.trim() || (esAlta && !validacion?.ok)) return;
    onGuardar({
      datos: { titulo: titulo.trim(), tipo, vigente_hasta: vigencia || null },
      fichero,
      contentType: validacion?.ok ? validacion.contentType : "",
    });
  };

  return (
    <form
      onSubmit={enviar}
      noValidate
      aria-label={esAlta ? "Subir un documento" : `Corregir ${documento.titulo}`}
      className="border-divider space-y-3 rounded-md border p-3"
    >
      {guardia && (
        <AvisoCambiosSinGuardar activo={fichero != null || titulo !== "" || vigencia !== ""} guardia={guardia} />
      )}
      {esAlta && politica && (
        <Field
          label="Fichero"
          htmlFor={`${id}-fichero`}
          hint={`Hasta ${formatTamano(politica.max_bytes)}. Se admiten ${extensionesAdmitidas(politica).join(", ")}.`}
          error={errorFichero}
        >
          <div className="flex flex-wrap items-center gap-2">
            <input
              ref={selector}
              type="file"
              className="hidden"
              accept={extensionesAdmitidas(politica).join(",")}
              onChange={elegir}
              aria-label="Elegir el fichero que se guarda"
            />
            <Button
              id={`${id}-fichero`}
              type="button"
              size="sm"
              variant="outline"
              onClick={() => selector.current?.click()}
              {...ariaDeField(`${id}-fichero`, { hint: true, error: errorFichero })}
            >
              {fichero ? "Elegir otro" : "Elegir fichero"}
            </Button>
            {fichero && <span className="text-tf-meta min-w-0 break-words">{fichero.name}</span>}
          </div>
        </Field>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Tipo" htmlFor={`${id}-tipo`}>
          <Select value={tipo} onValueChange={(valor) => setTipo(valor as TipoDocumentoBiblioteca)}>
            <SelectTrigger id={`${id}-tipo`}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {TIPOS_BIBLIOTECA.map((opcion) => (
                <SelectItem key={opcion} value={opcion}>
                  {TIPO_BIBLIOTECA_LABELS[opcion]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        {tipo === "certificado" && declaradas.length > 0 && (
          <Field
            label="Certificación declarada"
            htmlFor={`${id}-certificacion`}
            hint="Al elegirla, el documento toma su nombre y su fecha."
          >
            <Select
              value={enlazada}
              onValueChange={(valor) => {
                const elegida = declaradas.find((c) => c.nombre === valor);
                if (!elegida) return;
                setTitulo(elegida.nombre);
                if (elegida.vigente_hasta) setVigencia(elegida.vigente_hasta);
              }}
            >
              <SelectTrigger id={`${id}-certificacion`} {...ariaDeField(`${id}-certificacion`, { hint: true })}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NINGUNA} disabled>
                  Ninguna
                </SelectItem>
                {/* Dos filas del perfil pueden llamarse igual. */}
                {[...new Set(declaradas.map((c) => c.nombre))].map((nombre) => (
                  <SelectItem key={nombre} value={nombre}>
                    {nombre}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
        )}
        <Field label="Título" htmlFor={`${id}-titulo`} error={errorTitulo}>
          <Input
            id={`${id}-titulo`}
            value={titulo}
            maxLength={300}
            onChange={(evento) => setTitulo(evento.target.value)}
          />
        </Field>
        <Field label="Vigente hasta" htmlFor={`${id}-vigencia`} hint="Déjala vacía si no caduca.">
          <Input
            id={`${id}-vigencia`}
            type="date"
            value={vigencia}
            onChange={(evento) => setVigencia(evento.target.value)}
          />
        </Field>
      </div>
      <div className="flex items-center gap-1.5">
        <Button type="submit" size="sm" disabled={guardando}>
          {guardando ? "Guardando…" : esAlta ? "Guardar en la biblioteca" : "Guardar cambios"}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancelar} disabled={guardando}>
          Cancelar
        </Button>
      </div>
    </form>
  );
}
