"use client";

/** «En este dispositivo»: los avisos push de este móvil u ordenador. */

import type * as React from "react";
import { Aviso, Panel, PanelError, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useActivarPush, useDesactivarPush, useEstadoPush, useProbarPush } from "@/hooks/use-avisos-push";
import { esIOS, type EstadoPush } from "@/lib/avisos-push";
import { getErrorMessage } from "@/lib/query-feedback";

/** Qué pasa y cómo se arregla. Función: lo del iPhone solo se sabe en el navegador. */
function explicacion(estado: EstadoPush): React.ReactNode {
  switch (estado) {
    case "activos":
      return "Activados. Aquí te suena lo que entra en tu campana y te pide hacer algo.";
    case "apagados":
      return "Te enteras aunque no tengas Outvey abierto. En la pantalla no se ve de qué licitación es.";
    case "bloqueados":
      return esIOS()
        ? "Los tienes bloqueados. En los Ajustes del iPhone o iPad entra en Notificaciones, busca Outvey y permítelas."
        : "Los tienes bloqueados en este navegador. Pulsa el icono que hay a la izquierda de la dirección, busca Notificaciones y elige Permitir. En una app instalada, están en los ajustes del móvil.";
    case "sin-instalar":
      return (
        <>
          En iPhone y iPad solo llegan con Outvey en la pantalla de inicio, y con iOS 16.4 o posterior.
          <ol className="text-foreground mt-2 list-decimal space-y-1 pl-5">
            <li>Abre el menú Compartir del navegador.</li>
            <li>Elige «Añadir a pantalla de inicio».</li>
            <li>Abre Outvey desde su icono y vuelve aquí a activarlos.</li>
          </ol>
        </>
      );
    case "ios-antiguo":
      return "Hace falta iOS 16.4 o posterior. Actualízalo en los Ajustes del dispositivo, en General.";
    case "sin-soporte":
      return "Este navegador no los admite. Prueba con Chrome, Edge, Firefox o Safari al día.";
  }
}

/** El fallo del propio navegador viene en inglés y no dice qué hacer. */
const motivo = (error: unknown) =>
  error instanceof DOMException
    ? "El navegador no ha podido. Prueba otra vez; si sigue igual, puede que tu red bloquee los avisos."
    : getErrorMessage(error, "accion");

export function EsteDispositivo({ clavePublica }: { clavePublica: string }) {
  const { data: estado, error, refetch } = useEstadoPush();
  const activar = useActivarPush(clavePublica);
  const desactivar = useDesactivarPush();
  const prueba = useProbarPush();
  // Solo cuenta lo último que se pulsó.
  const ultima = [activar, desactivar, prueba].reduce((a, b) => (b.submittedAt > a.submittedAt ? b : a));
  const enviado = ultima === prueba ? prueba.data?.enviado : undefined;

  return (
    <Panel>
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 flex-1 basis-72">
          <PanelTitle as="h2" title="En este dispositivo" className="mb-1" />
          {error ? (
            <PanelError
              variant="inline"
              title="No se pudo saber si están activados"
              error={error}
              onRetry={() => void refetch()}
            />
          ) : estado ? (
            <div className="text-tf-body text-muted-foreground max-w-[66ch] text-pretty">{explicacion(estado)}</div>
          ) : (
            <Skeleton className="h-5 w-full max-w-96" />
          )}
        </div>
        {estado === "apagados" && (
          <Button disabled={activar.isPending} onClick={() => activar.mutate(Notification.requestPermission())}>
            {activar.isPending ? "Activando…" : "Activar los avisos"}
          </Button>
        )}
        {estado === "activos" && (
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" disabled={prueba.isPending} onClick={() => prueba.mutate()}>
              {prueba.isPending ? "Enviando…" : "Enviar una de prueba"}
            </Button>
            <Button variant="ghost" disabled={desactivar.isPending} onClick={() => desactivar.mutate()}>
              Desactivar
            </Button>
          </div>
        )}
      </div>
      <p role="status" className="text-tf-body font-medium">
        {enviado && (
          <span className="mt-3 block">Enviada. Si no la ves, mira el modo no molestar del dispositivo.</span>
        )}
      </p>
      {(ultima.error || enviado === false) && (
        <Aviso tone="warning" role="alert" className="mt-3">
          {ultima.error ? motivo(ultima.error) : "No ha salido. Prueba otra vez en un rato."}
        </Aviso>
      )}
    </Panel>
  );
}
