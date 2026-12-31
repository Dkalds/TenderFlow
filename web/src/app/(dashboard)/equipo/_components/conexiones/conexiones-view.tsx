"use client";

/**
 * Conexiones (CU-33 y CU-41): a qué programas avisa Outvey y a cuál no le llega, con el
 * arreglo al lado; y qué llaves abren los datos del equipo desde fuera.
 */

import * as React from "react";
import { PanelError, SUPERFICIE_PANEL } from "@/components/console/panel";
import { FraseBanda } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import { Skeleton } from "@/components/ui/skeleton";
import { useMediaQuery } from "@/hooks/use-media-query";
import type { Organization } from "@/hooks/use-organization";
import { usePingWebhook, useWebhooksDeEquipo } from "@/hooks/use-webhooks";
import { cn } from "@/lib/utils";
import { SecretoNuevo } from "../../../mi-perfil/_components/cuenta/secreto-nuevo";
import { falla, fraseConexiones } from "../../_lib/conexiones";
import { Cables } from "./cables";
import { ConexionAbierta } from "./conexion-abierta";
import { FormularioConexion } from "./formulario-conexion";
import { Llaves } from "./llaves";

export function ConexionesView({ organizacion }: { organizacion: Organization }) {
  const { data, isPending, error, refetch } = useWebhooksDeEquipo(organizacion.id);
  const [elegida, setElegida] = React.useState<number | "nueva" | null>(null);
  const [probando, setProbando] = React.useState<number | null>(null);
  /** La que se acaba de conectar, si su prueba llegó. */
  const [estrenada, setEstrenada] = React.useState<number | null>(null);
  /** Las claves de firma recién creadas: no se vuelven a ver, así que cada una sigue hasta que se diga. */
  const [claves, setClaves] = React.useState<{ secreto: string; nota: string }[]>([]);
  const ping = usePingWebhook(organizacion.id);
  const ficha = React.useRef<HTMLElement>(null);
  const alLado = useMediaQuery("(min-width: 80rem)");

  const conexiones = data ?? [];
  // De entrada, la que no responde: es a lo que se viene.
  const abierta =
    elegida === "nueva"
      ? undefined
      : (conexiones.find(({ id }) => id === elegida) ?? conexiones.find(falla) ?? conexiones[0]);
  const ensenarClave = (secreto: string, nota: string) => setClaves((antes) => [...antes, { secreto, nota }]);
  const ver = (cual: number | "nueva") => {
    setElegida(cual);
    setEstrenada(null);
    if (!alLado) requestAnimationFrame(() => ficha.current?.scrollIntoView?.({ block: "nearest" }));
  };
  // Se estrena con una prueba: si no llega, se sabe aquí y no el día que haga falta.
  const estrenar = async (id: number, nombre: string, secreto: string | null) => {
    ver(id);
    if (secreto) ensenarClave(secreto, `Con ella, ${nombre} comprueba que el aviso es nuestro.`);
    setProbando(id);
    const prueba = await ping.mutateAsync(id).catch(() => null);
    setProbando(null);
    if (prueba?.success) setEstrenada(id);
  };

  return (
    <div className="h-full overflow-y-auto">
      <div className="bg-rail xl:grid xl:grid-cols-[minmax(0,1fr)_26rem]">
        <section
          aria-label="A qué programas avisa Outvey"
          className={cn(MARCO, "min-w-0 px-4 pt-3 pb-4 md:px-7 md:pb-9")}
        >
          <div aria-live="polite">
            {data ? (
              <FraseBanda {...fraseConexiones(data)} />
            ) : isPending ? (
              <Skeleton className="h-20 w-full max-w-lg rounded-md" />
            ) : null}
          </div>
          {error ? (
            <PanelError
              variant="inline"
              title="No se pudo leer a qué programas avisa Outvey"
              error={error}
              onRetry={() => void refetch()}
            />
          ) : data ? (
            <div className="mt-4 md:mt-8">
              <Cables
                conexiones={conexiones}
                abierta={abierta?.id ?? null}
                nueva={!abierta}
                probando={probando}
                onAbrir={ver}
                onNueva={() => ver("nueva")}
              />
            </div>
          ) : (
            <Skeleton className="mt-8 h-64 w-full" />
          )}
        </section>
        {data ? (
          <div className="px-3 pb-4 xl:py-2 xl:pr-6 xl:pl-0">
            <section
              ref={ficha}
              aria-label={abierta ? "Conexión elegida" : "Conectar un programa"}
              className={cn(SUPERFICIE_PANEL, "text-tf-body p-4 md:p-5.5 xl:sticky xl:top-2")}
            >
              {claves.map(({ secreto, nota }) => (
                <div key={secreto} className="mb-4">
                  <SecretoNuevo
                    secreto={secreto}
                    onCerrar={() => setClaves((antes) => antes.filter((otra) => otra.secreto !== secreto))}
                  >
                    {nota}
                  </SecretoNuevo>
                </div>
              ))}
              {abierta ? (
                <ConexionAbierta
                  key={abierta.id}
                  organizationId={organizacion.id}
                  conexion={abierta}
                  estrenada={estrenada === abierta.id}
                  probando={probando === abierta.id}
                  onActuar={() => {
                    setElegida(abierta.id);
                    setEstrenada(null);
                  }}
                  onProbando={setProbando}
                  onClave={ensenarClave}
                />
              ) : (
                <FormularioConexion
                  organizationId={organizacion.id}
                  onHecho={(id, nombre, secreto) => void estrenar(id, nombre, secreto)}
                  onCerrar={conexiones.length ? () => setElegida(null) : undefined}
                />
              )}
            </section>
          </div>
        ) : null}
      </div>
      {organizacion.is_personal ? null : (
        <div className="px-4 py-6 md:px-7 md:py-8">
          <Llaves organizationId={organizacion.id} />
        </div>
      )}
    </div>
  );
}
