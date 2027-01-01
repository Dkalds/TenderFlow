"use client";

/**
 * Conexiones: lo que entra en tu cuenta sin ser tú. Tus claves de API (CU-14),
 * el feed de tus alertas y los asistentes que consultan Outvey en tu nombre
 * (CU-50).
 *
 * El secreto de una clave se enseña **una sola vez**, al crearla y al rotarla, en
 * un aviso que no desaparece solo (`SecretoNuevo`).
 *
 * El feed nace con su propia clave, que solo lee tus alertas: su URL la lleva
 * dentro, y si se filtra no abre nada más.
 */

import * as React from "react";
import { Plus } from "lucide-react";
import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { EnlaceIr, Panel, PanelError, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useClaves, useClientesConectados, useCrearClave, useDesconectarCliente } from "@/hooks/use-ajustes";
import { useActiveOrganizationId } from "@/hooks/use-organization";
import { formatDateTime, formatRelativeTime } from "@/lib/utils";
import { ClaveFila } from "./clave-fila";
import { ConectarAsistente } from "./conectar-asistente";
import { FeedAlertas, SCOPE_FEED_ALERTAS } from "./feed-alertas";
import { Fila, LISTA_FILAS } from "./fila";
import { SecretoNuevo } from "./secreto-nuevo";

/** Lo recién creado, que solo se ve ahora: la clave o el feed con ella dentro. */
type Reciente = { que: "clave"; token: string; nota?: string } | { que: "feed"; token: string };

function NuevaClave({ onCreada }: { onCreada: (token: string) => void }) {
  const crear = useCrearClave();
  const [nombre, setNombre] = React.useState("");
  const [falta, setFalta] = React.useState(false);

  return (
    <form
      className="bg-muted mb-4 space-y-3 rounded-md p-3"
      onSubmit={(evento) => {
        evento.preventDefault();
        const name = nombre.trim();
        setFalta(!name);
        if (name) crear.mutate({ name }, { onSuccess: (nueva) => onCreada(nueva.api_key) });
      }}
    >
      <p className="text-tf-body text-muted-foreground text-pretty">
        Con ella, tus sistemas consultan Outvey en tu nombre sin pasar por el navegador. Deja de valer si cambias la
        contraseña.
      </p>
      <div className="flex flex-wrap items-end gap-2">
        <Field
          label="Nombre"
          htmlFor="nombre-clave"
          error={falta ? "Ponle un nombre para reconocerla después." : undefined}
          className="min-w-44 flex-1"
        >
          <Input
            id="nombre-clave"
            value={nombre}
            maxLength={80}
            placeholder="Por ejemplo, Power BI"
            className="bg-card"
            onChange={(evento) => setNombre(evento.target.value)}
          />
        </Field>
        <Button type="submit" disabled={crear.isPending}>
          {crear.isPending ? "Creando…" : "Crear"}
        </Button>
      </div>
      <ErrorDeAccion error={crear.error} accion="crear la clave" />
    </form>
  );
}

export function Conexiones() {
  const claves = useClaves();
  const clientes = useClientesConectados();
  const desconectar = useDesconectarCliente();
  const feed = useCrearClave();
  const organizationId = useActiveOrganizationId();
  const [abierto, setAbierto] = React.useState<"clave" | "asistente" | null>(null);
  const [reciente, setReciente] = React.useState<Reciente | null>(null);
  const alternar = (que: typeof abierto) => setAbierto(abierto === que ? null : que);
  const conectar = clientes.data?.connect;

  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="Conexiones"
        actions={
          <Button size="sm" variant="outline" aria-expanded={abierto === "clave"} onClick={() => alternar("clave")}>
            <Plus aria-hidden="true" />
            Nueva clave
          </Button>
        }
      />
      {reciente?.que === "clave" && (
        <div className="mb-4">
          <SecretoNuevo secreto={reciente.token} onCerrar={() => setReciente(null)}>
            {reciente.nota}
          </SecretoNuevo>
        </div>
      )}
      {abierto === "clave" && (
        <NuevaClave
          onCreada={(token) => {
            setReciente({ que: "clave", token });
            setAbierto(null);
          }}
        />
      )}
      <ul className={LISTA_FILAS}>
        {claves.isPending ? (
          <li className="pb-3">
            <Skeleton className="h-12 w-full rounded-md" />
          </li>
        ) : claves.error ? (
          <li className="pb-3">
            <PanelError
              variant="inline"
              title="No se pudieron cargar tus claves"
              error={claves.error}
              onRetry={() => void claves.refetch()}
            />
          </li>
        ) : claves.data.items?.length ? (
          claves.data.items.map((clave) => (
            <ClaveFila
              key={clave.id}
              clave={clave}
              onRotada={(token, nota) => setReciente({ que: "clave", token, nota })}
            />
          ))
        ) : (
          <Fila titulo="Claves de API" detalle="Ninguna. Sirven para llevar los datos a tu Power BI o a tu CRM." />
        )}
        <Fila
          titulo="Alertas por RSS"
          detalle="Tus alertas en Feedly, Inoreader o Thunderbird, con su propia clave."
          accion={
            <Button
              size="sm"
              variant="outline"
              disabled={feed.isPending || reciente?.que === "feed"}
              onClick={() =>
                feed.mutate(
                  { name: "Alertas por RSS", scopes: SCOPE_FEED_ALERTAS },
                  { onSuccess: (nueva) => setReciente({ que: "feed", token: nueva.api_key }) },
                )
              }
            >
              Crear enlace
            </Button>
          }
        >
          {reciente?.que === "feed" ? (
            <FeedAlertas
              token={reciente.token}
              organizationId={organizationId ?? null}
              onCerrar={() => setReciente(null)}
            />
          ) : (
            feed.error && <ErrorDeAccion error={feed.error} accion="crear el enlace" />
          )}
        </Fila>
        {clientes.isPending ? (
          <li aria-busy="true" className="py-3">
            <Skeleton className="h-12 w-full rounded-md" />
          </li>
        ) : clientes.error ? (
          <li className="py-3">
            <PanelError
              variant="inline"
              title="No se pudieron cargar tus aplicaciones"
              error={clientes.error}
              onRetry={() => void clientes.refetch()}
            />
          </li>
        ) : (
          clientes.data.items?.map((cliente) => {
            const nombre = cliente.client_name || "Aplicación sin nombre";
            return (
              <Fila
                key={cliente.id}
                titulo={nombre}
                detalle={
                  <>
                    {cliente.organization_id != null && cliente.connected_at && (
                      <span className="block">
                        Consulta {cliente.organization_name || "una organización que ya no existe"} · Conectada el{" "}
                        {formatDateTime(new Date(cliente.connected_at))}
                      </span>
                    )}
                    Acceso renovado {formatRelativeTime(cliente.renewed_at)} · Caduca{" "}
                    {formatDateTime(new Date(cliente.expires_at))} si no se renueva
                  </>
                }
                accion={
                  <Button
                    size="sm"
                    variant="outline"
                    aria-label={`Desconectar ${nombre}`}
                    disabled={desconectar.isPending && desconectar.variables === cliente.id}
                    onClick={() => desconectar.mutate(cliente.id)}
                  >
                    Desconectar
                  </Button>
                }
              >
                {desconectar.error && desconectar.variables === cliente.id && (
                  <ErrorDeAccion error={desconectar.error} accion="desconectar la aplicación" />
                )}
              </Fila>
            );
          })
        )}
        {/* Solo si el servidor lo ofrece: sin `connect` no se promete nada. */}
        {conectar && (
          <Fila
            titulo="Claude u otro asistente"
            detalle="Le preguntas por lo que lleva tu organización. Solo consulta."
            accion={
              <Button
                size="sm"
                variant="outline"
                aria-label="Conectar un asistente"
                aria-expanded={abierto === "asistente"}
                onClick={() => alternar("asistente")}
              >
                Conectar
              </Button>
            }
          >
            {abierto === "asistente" && <ConectarAsistente conectar={conectar} />}
          </Fila>
        )}
      </ul>
      <p className="mt-3">
        <EnlaceIr href="/equipo?tab=integraciones">Las claves de tu organización, en Equipo › Conexiones</EnlaceIr>
      </p>
    </Panel>
  );
}
