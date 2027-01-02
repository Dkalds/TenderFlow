"use client";

/**
 * Aviso persistente con una clave recién acuñada, al crearla o al rotarla.
 *
 * No se va solo: no hay endpoint que vuelva a exponer el token (la base guarda
 * su hash), y un toast efímero para un valor irrecuperable sería una trampa.
 * Mismo criterio que la pantalla de webhooks.
 */

import * as React from "react";
import { Copy } from "lucide-react";
import { Aviso } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { copiarAlPortapapeles } from "@/lib/portapapeles";

export function SecretoNuevo({
  secreto,
  children,
  onCerrar,
}: {
  secreto: string;
  /** Lo que hay que saber además del token: hasta cuándo vale la anterior. */
  children?: React.ReactNode;
  onCerrar: () => void;
}) {
  // El botón que la creó se desactiva o se va, y el foco caería al documento.
  // `useLayoutEffect`: con el aviso ya en pantalla, el foco no puede ir detrás.
  const copiar = React.useRef<HTMLButtonElement>(null);
  React.useLayoutEffect(() => copiar.current?.focus(), [secreto]);
  return (
    <Aviso tone="warning" role="alert" title="Guarda esta clave ahora">
      <p className="text-muted-foreground">No se puede volver a ver. Si la pierdes, tendrás que crear otra.</p>
      {children && <p className="mt-1">{children}</p>}
      <code className="bg-muted text-tf-meta mt-2 block overflow-x-auto rounded-md p-2 font-mono">{secreto}</code>
      <div className="mt-2 flex gap-2">
        <Button
          ref={copiar}
          size="sm"
          variant="outline"
          onClick={() => void copiarAlPortapapeles(secreto, "Clave copiada")}
        >
          <Copy aria-hidden="true" />
          Copiar
        </Button>
        <Button size="sm" variant="ghost" onClick={onCerrar}>
          Ya la he guardado
        </Button>
      </div>
    </Aviso>
  );
}
