"use client";

/**
 * Los dos pasos del alta: añadir la cuenta a la app del móvil y confirmar con
 * el primer código que da.
 *
 * El QR es el camino normal desde un ordenador y se dibuja en el navegador: la
 * clave no sale a ningún servicio de imágenes. En el móvil no se pinta —no se
 * puede escanear la pantalla que se tiene en la mano— y el enlace `otpauth://`
 * abre la app con la cuenta ya rellena. La clave en bloques de cuatro sirve para
 * teclearla, y el URI entero se puede copiar porque varios gestores de
 * contraseñas lo aceptan tal cual.
 */

import * as React from "react";
import { Copy } from "lucide-react";
import { QRCodeSVG } from "qrcode.react";
import { Aviso } from "@/components/console/panel";
import { AvisoReautenticacion } from "@/components/console/aviso-reautenticacion";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { copiarAlPortapapeles } from "@/lib/portapapeles";
import { pideReautenticacion } from "@/lib/reautenticacion";
import { useConfirmarAlta } from "../_hooks/use-segundo-factor";
import {
  agruparSecreto,
  codigoTotpValido,
  limpiarCodigo,
  mensajeDelSegundoFactor,
  secretoDeUri,
} from "../_lib/segundo-factor";
import { BloqueAjuste } from "./bloque-ajuste";

export function SegundoFactorAlta({
  uri,
  onConfirmada,
  onCancelar,
}: {
  uri: string;
  onConfirmada: (codigosDeRecuperacion: string[]) => void;
  onCancelar: () => void;
}) {
  const confirmar = useConfirmarAlta();
  const [codigo, setCodigo] = React.useState("");
  const id = React.useId();
  const secreto = secretoDeUri(uri);
  const limpio = limpiarCodigo(codigo);

  const enviar = (evento: React.FormEvent) => {
    evento.preventDefault();
    if (!codigoTotpValido(limpio)) return;
    confirmar.mutate(limpio, { onSuccess: (respuesta) => onConfirmada(respuesta.recovery_codes) });
  };

  return (
    <BloqueAjuste
      titulo="Activar la verificación en dos pasos"
      explicacion="Dos pasos: añadir la cuenta a la app del móvil y confirmar con el primer código que te dé."
    >
      <ol className="text-tf-body space-y-5">
        <li>
          <p className="font-medium">1. Añade Outvey a tu app de autenticación</p>
          <p className="text-muted-foreground mt-1 max-w-[62ch]">
            <span className="max-md:hidden">Escanea este código con la app. Si no puedes, elige</span>
            <span className="md:hidden">Abre la app con el botón de abajo, o elige en ella</span> añadir una cuenta con
            clave de configuración y escribe la clave. Es basada en tiempo y de seis cifras. En la app aparecerá como
            TenderFlow, el nombre anterior de Outvey.
          </p>
          {secreto && (
            // Con su zona de silencio y siempre en negro sobre blanco, también en
            // tema oscuro: invertido, varias apps no lo leen.
            <QRCodeSVG
              value={uri}
              size={176}
              marginSize={4}
              title="Código QR para tu app de autenticación"
              className="border-divider mt-3 rounded-md border max-md:hidden"
            />
          )}
          {secreto ? (
            <code className="bg-muted text-tf-body mt-2 block rounded-md p-2 font-mono break-all">
              {agruparSecreto(secreto)}
            </code>
          ) : (
            <Aviso tone="danger" className="mt-2">
              La respuesta no traía la clave. Cancela y vuelve a empezar.
            </Aviso>
          )}
          <div className="mt-2 flex flex-wrap gap-2">
            {secreto && (
              <Button size="sm" variant="outline" onClick={() => void copiarAlPortapapeles(secreto, "Clave copiada")}>
                <Copy aria-hidden="true" />
                Copiar clave
              </Button>
            )}
            <Button size="sm" variant="ghost" onClick={() => void copiarAlPortapapeles(uri, "Enlace copiado")}>
              Copiar enlace otpauth
            </Button>
            <Button size="sm" variant="ghost" asChild>
              <a href={uri}>Abrir en la app (desde el móvil)</a>
            </Button>
          </div>
        </li>
        <li>
          <p className="font-medium">2. Escribe el código que te da la app</p>
          <form className="mt-2 flex flex-wrap items-end gap-2" onSubmit={enviar}>
            <Field label="Código de seis cifras" htmlFor={`${id}-codigo`}>
              <Input
                id={`${id}-codigo`}
                value={codigo}
                onChange={(evento) => setCodigo(evento.target.value)}
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={9}
                className="w-36 font-mono"
              />
            </Field>
            <Button type="submit" size="sm" disabled={!codigoTotpValido(limpio) || confirmar.isPending}>
              Confirmar
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={onCancelar} disabled={confirmar.isPending}>
              Cancelar
            </Button>
          </form>
          {confirmar.error &&
            (pideReautenticacion(confirmar.error) ? (
              <AvisoReautenticacion accion="activar la verificación en dos pasos" />
            ) : (
              <Aviso tone="danger" className="mt-2">
                {mensajeDelSegundoFactor(confirmar.error)}
              </Aviso>
            ))}
        </li>
      </ol>
    </BloqueAjuste>
  );
}
