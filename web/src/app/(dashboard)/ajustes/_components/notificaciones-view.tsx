"use client";

/**
 * Preferencias de notificación (C2.7).
 *
 * **El catálogo lo sirve el backend entero**: qué avisos hay, en qué grupo van,
 * por qué canales salen y con qué frecuencias. Una lista escrita aquí se queda
 * atrás en cuanto nace un aviso (ADR-014, invariante 3) y fue peor que eso:
 * ofrecía las tres frecuencias en los tres canales de cualquier aviso, y la
 * mayoría de las combinaciones no las miraba nadie al enviar.
 *
 * Un ajuste que nadie ha tocado se pinta con el **defecto de su canal**, que
 * también viene del backend. Pintarlo como «off» sería mentir: el aviso sí
 * llega, y el usuario creería haberlo desactivado.
 */

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { Aviso, EnlaceIr, Panel, PanelEmpty, PanelError } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { type NotificationPreference, useGuardarPreferencias, usePreferencias } from "@/hooks/use-ajustes";
import type { NotificationPreferencesResult } from "@/lib/api-types";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { BloqueAjuste } from "./bloque-ajuste";
import { type Canal, type Frecuencia, PreferenciaControl } from "./preferencia-control";

type Tipo = NonNullable<NotificationPreferencesResult["tipos"]>[number];
type Cambiar = (tipo: string, canal: Canal["canal"], frecuencia: Frecuencia) => void;

/** Los dos que son de cada persona; el webhook va aparte, porque es del equipo. */
const COLUMNAS = [
  { canal: "in_app", label: "En la aplicación" },
  { canal: "email", label: "Correo" },
] as const;

const REJILLA = "sm:grid sm:grid-cols-[minmax(0,1fr)_7rem_10rem] sm:items-center sm:gap-x-4";

/** Las mismas columnas que `BloqueAjuste`: aquí los grupos comparten hoja y rótulos. */
const DOS_COLUMNAS = "lg:grid lg:grid-cols-[17rem_minmax(0,1fr)] lg:gap-x-10";

function porGrupo(tipos: Tipo[]): [string, Tipo[]][] {
  const grupos = new Map<string, Tipo[]>();
  for (const tipo of tipos) grupos.set(tipo.grupo, [...(grupos.get(tipo.grupo) ?? []), tipo]);
  return [...grupos];
}

/** El aviso de quien llega desde el enlace de baja de un correo. Sale una vez. */
function AvisoDeBaja() {
  const params = useSearchParams();
  const [baja] = React.useState(() => params.get("baja") === "1");
  React.useEffect(() => {
    if (!baja) return;
    const query = queryActual();
    query.delete("baja");
    reemplazarQuery(query);
  }, [baja]);
  if (!baja) return null;
  return (
    <Aviso tone="success" title="Ya no recibirás ese correo">
      Hemos apagado el correo de ese aviso. Los demás siguen como estaban; aquí puedes cambiarlos.
    </Aviso>
  );
}

function Fila({ tipo, valorDe, onCambiar }: { tipo: Tipo; valorDe: ValorDe; onCambiar: Cambiar }) {
  return (
    <li className={`py-3 last:pb-0 ${REJILLA}`}>
      <p className="text-tf-body">{tipo.label}</p>
      {COLUMNAS.map(({ canal, label }) => {
        const opcion = tipo.canales.find((c) => c.canal === canal);
        if (!opcion) {
          return (
            <span key={canal} className="text-tf-meta text-muted-foreground max-sm:hidden">
              <span aria-hidden="true">—</span>
              <span className="sr-only">{label}: no disponible</span>
            </span>
          );
        }
        return (
          <div key={canal} className="flex items-center justify-between gap-3 max-sm:mt-2">
            <span className="text-tf-meta text-muted-foreground sm:hidden" aria-hidden="true">
              {label}
            </span>
            <PreferenciaControl
              nombre={`${tipo.label}: ${label.toLowerCase()}`}
              canal={opcion}
              valor={valorDe(tipo.tipo, opcion)}
              onCambiar={(valor) => onCambiar(tipo.tipo, canal, valor)}
            />
          </div>
        );
      })}
    </li>
  );
}

type ValorDe = (tipo: string, canal: Canal) => Frecuencia;

function Preferencias({ data }: { data: NotificationPreferencesResult }) {
  const guardar = useGuardarPreferencias();
  const tipos = data.tipos ?? [];

  /** La fijada en Ajustes, o el defecto de ese aviso en ese canal. */
  const valorDe: ValorDe = (tipo, canal) =>
    data.items?.find((p) => p.tipo === tipo && p.canal === canal.canal && p.organization_id == null)?.frecuencia ??
    canal.defecto;

  const cambiar: Cambiar = (tipo, canal, frecuencia) => {
    // Se manda **solo lo que el usuario tocó**: el PUT del backend añade o
    // pisa, no reemplaza el conjunto, así que enviar la tabla entera
    // materializaría como decisión explícita cada defecto que nadie eligió.
    guardar.mutate([{ tipo, canal, frecuencia, organization_id: null } satisfies NotificationPreference]);
  };

  const personales = tipos.filter((t) => t.canales.some((c) => c.canal !== "webhook"));
  const deWebhook = tipos.flatMap((t) => {
    const canal = t.canales.find((c) => c.canal === "webhook");
    return canal ? [{ tipo: t, canal }] : [];
  });

  if (personales.length === 0) {
    return (
      <PanelEmpty
        title="No hay avisos configurables"
        hint="Cuando haya un tipo de aviso disponible, aparecerá aquí con sus canales."
      />
    );
  }

  return (
    <>
      <Panel className="py-5 md:px-6">
        <div className={DOS_COLUMNAS}>
          <h2 className="font-display text-tf-lede font-semibold">Qué avisos quieres recibir</h2>
          {/* Los rótulos de columna, una vez: se repetían en cada aviso. */}
          <div className={`items-end max-sm:hidden ${REJILLA}`} aria-hidden="true">
            <span />
            {COLUMNAS.map(({ canal, label }) => (
              <span key={canal} className="text-tf-meta text-muted-foreground font-medium">
                {label}
              </span>
            ))}
          </div>
        </div>
        <div className="divide-divider border-divider mt-3 divide-y border-t">
          {porGrupo(personales).map(([grupo, avisos]) => (
            <section key={grupo} aria-label={grupo} className={`py-4 last:pb-0 ${DOS_COLUMNAS}`}>
              <h3 className="text-tf-body font-semibold max-lg:mb-1 lg:pt-5">{grupo}</h3>
              <ul className="divide-divider divide-y">
                {avisos.map((tipo) => (
                  <Fila key={tipo.tipo} tipo={tipo} valorDe={valorDe} onCambiar={cambiar} />
                ))}
              </ul>
            </section>
          ))}
        </div>
      </Panel>

      {deWebhook.length > 0 && (
        <BloqueAjuste
          titulo="Webhooks de tu organización"
          explicacion="Si tu organización envía estos avisos a Slack, Teams u otro sistema, el envío es de todo el equipo: solo se detiene cuando lo apagan todas las personas a las que avisa."
        >
          <ul className="divide-divider divide-y">
            {deWebhook.map(({ tipo, canal }) => (
              <li key={tipo.tipo} className="flex items-center justify-between gap-4 py-3 first:pt-0 last:pb-0">
                <span className="text-tf-body">{tipo.label}</span>
                <PreferenciaControl
                  nombre={`${tipo.label}: webhook`}
                  canal={canal}
                  valor={valorDe(tipo.tipo, canal)}
                  onCambiar={(valor) => cambiar(tipo.tipo, "webhook", valor)}
                />
              </li>
            ))}
          </ul>
        </BloqueAjuste>
      )}
    </>
  );
}

export default function NotificacionesView() {
  const { data, isPending, error, refetch } = usePreferencias();

  return (
    <div className="space-y-4">
      <AvisoDeBaja />
      {isPending ? (
        <Skeleton className="h-64 w-full rounded-xl" />
      ) : error ? (
        <PanelError title="No se pudieron cargar tus preferencias" error={error} onRetry={() => void refetch()} />
      ) : (
        <Preferencias data={data} />
      )}
      <EnlaceIr href="/mi-watchlist">Las alertas de tus búsquedas se configuran en Mi Watchlist</EnlaceIr>
    </div>
  );
}
