"use client";

/**
 * Los pasos para conectar el asistente propio (Claude, un IDE, ChatGPT…) a la
 * organización (CU-50).
 *
 * Quién puede autorizarlo lo dice el servidor (`blocked_reason`): seguir los
 * pasos para acabar en una denegación es peor que saberlo antes.
 */

import { Copy } from "lucide-react";
import { Aviso } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import type { McpClientsResult } from "@/lib/api-types";
import { copiarAlPortapapeles } from "@/lib/portapapeles";

type Conexion = NonNullable<McpClientsResult["connect"]>;

const MOTIVOS: Record<NonNullable<Conexion["blocked_reason"]>, string> = {
  other_provider:
    "La conexión se autoriza entrando con Google, y tu cuenta entra con otro proveedor. De momento no puedes conectar un asistente con ella.",
  no_google_access:
    "La conexión se autoriza entrando con Google, y tu correo no tiene concedido ese acceso. Pídelo antes de seguir los pasos.",
};

export function ConectarAsistente({ conectar }: { conectar: Conexion }) {
  return (
    <div className="space-y-3">
      <p className="text-tf-body text-muted-foreground max-w-[62ch] text-pretty">
        Pregunta por lo que lleva tu organización: qué vence esta semana, en qué fase está una oportunidad o qué pide un
        pliego. No puede cambiar nada.
      </p>
      {conectar.blocked_reason ? (
        <Aviso tone="warning" title="Tu cuenta no puede conectarlo todavía">
          <p className="text-muted-foreground">{MOTIVOS[conectar.blocked_reason]}</p>
        </Aviso>
      ) : (
        <>
          <div className="flex items-end gap-2">
            <Field label="URL de conexión" htmlFor="url-asistente" className="min-w-0 flex-1">
              <Input
                id="url-asistente"
                readOnly
                value={conectar.url}
                className="font-mono"
                onFocus={(event) => event.currentTarget.select()}
              />
            </Field>
            <Button
              variant="outline"
              onClick={() => void copiarAlPortapapeles(conectar.url, "URL de conexión copiada")}
            >
              <Copy aria-hidden="true" />
              Copiar
            </Button>
          </div>
          <ol className="text-tf-body list-decimal space-y-1.5 pl-5">
            <li>En los ajustes de tu asistente, añade un conector personalizado (MCP) y pega la URL.</li>
            <li>Entra con Google, con el mismo correo que usas en Outvey.</li>
            <li>Elige la organización que podrá consultar y autoriza.</li>
          </ol>
          <p className="text-tf-body text-muted-foreground max-w-[62ch] text-pretty">
            ChatGPT necesita un paso previo: usa una dirección de vuelta distinta en cada conexión y tenemos que darla
            de alta antes.
          </p>
        </>
      )}
      <p className="text-tf-body text-muted-foreground max-w-[62ch] text-pretty">
        Lo que consultes sale de Outvey hacia el proveedor de tu asistente: licitaciones, empresas, órganos,
        oportunidades, agenda y contratos de la cartera. No salen los precios de tus ofertas, los motivos de las
        decisiones, los comentarios ni los documentos.
      </p>
    </div>
  );
}
