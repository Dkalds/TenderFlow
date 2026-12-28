"use client";

/**
 * Conectar el asistente propio (Claude, un IDE, ChatGPT…) a la organización (CU-50).
 *
 * Solo sale si el servidor lo ofrece (`connect`): con el ajuste apagado, o si no se
 * pudo preguntar, no se promete nada. Quién puede autorizarlo también lo dice el
 * servidor (`blocked_reason`): seguir los pasos para acabar en una denegación es
 * peor que saberlo antes. Lo ya conectado va debajo, en `AplicacionesCard`.
 */

import { Copy } from "lucide-react";
import { Aviso, Panel, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useClientesConectados } from "@/hooks/use-ajustes";
import type { McpClientsResult } from "@/lib/api-types";
import { copiarAlPortapapeles } from "@/lib/portapapeles";
import { AplicacionesCard } from "./aplicaciones-card";

const MOTIVOS: Record<NonNullable<NonNullable<McpClientsResult["connect"]>["blocked_reason"]>, string> = {
  other_provider:
    "La conexión se autoriza entrando con Google, y tu cuenta entra con otro proveedor. De momento no puedes conectar un asistente con ella.",
  no_google_access:
    "La conexión se autoriza entrando con Google, y tu correo no tiene concedido ese acceso. Pídelo antes de seguir los pasos.",
};

export function AsistenteCard() {
  const conectar = useClientesConectados().data?.connect;
  if (!conectar) return null;

  return (
    <>
      <Panel>
        <PanelTitle title="Conecta tu asistente" as="h2" />
        <p className="text-tf-meta text-muted-foreground mb-3">
          Pregunta desde Claude u otro asistente de IA por lo que lleva tu organización: qué vence esta semana, en qué
          fase está una oportunidad o qué pide un pliego. Solo consulta; no puede cambiar nada.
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
                size="sm"
                variant="outline"
                onClick={() => void copiarAlPortapapeles(conectar.url, "URL de conexión copiada")}
              >
                <Copy aria-hidden="true" />
                Copiar
              </Button>
            </div>
            <ol className="text-tf-meta mt-3 list-decimal space-y-1 pl-5">
              <li>En los ajustes de tu asistente, añade un conector personalizado (MCP) y pega la URL.</li>
              <li>Entra con Google, con el mismo correo que usas en TenderFlow.</li>
              <li>Elige la organización que podrá consultar y autoriza.</li>
            </ol>
            <p className="text-tf-meta text-muted-foreground mt-3">
              ChatGPT necesita un paso previo: usa una dirección de vuelta distinta en cada conexión y tenemos que darla
              de alta antes.
            </p>
          </>
        )}
        <p className="text-tf-meta text-muted-foreground mt-3">
          Lo que consultes sale de TenderFlow hacia el proveedor de tu asistente: licitaciones, oportunidades, agenda y
          contratos de la cartera. No salen los precios de tus ofertas, los motivos de las decisiones, los comentarios
          ni los documentos.
        </p>
      </Panel>
      <AplicacionesCard />
    </>
  );
}
