"use client";

/**
 * Las claves de API de la organización (CU-41), dibujadas como llaves: el largo de la caña
 * es lo que le queda a cada una.
 *
 * Una clave personal muere con la cuenta que la creó. Estas son del equipo: siguen abriendo
 * cuando su autor se va, y se avisa para cambiarlas, porque pudo quedarse una copia.
 */

import * as React from "react";
import { Plus } from "lucide-react";
import { PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useClavesDeOrganizacion } from "@/hooks/use-ajustes";
import { medidas } from "@/lib/medidas";
import { cn, formatDate, formatNumber, formatRelativeTime } from "@/lib/utils";
import { RevocarClaveDialog, RotarClaveDialog } from "../../../mi-perfil/_components/cuenta/clave-dialogos";
import { SecretoNuevo } from "../../../mi-perfil/_components/cuenta/secreto-nuevo";
import { type Llave, repartirLlaves, tituloLlaves } from "../../_lib/conexiones";
import { etiquetaPermiso } from "../../_lib/permisos-clave";
import { ENLACE } from "../personas/ficha-persona";
import { FormularioLlave } from "./formulario-llave";

export function Llaves({ organizationId }: { organizationId: number }) {
  const { data, isPending, error, refetch } = useClavesDeOrganizacion(organizationId);
  const [ahora] = React.useState(() => Date.now());
  const [creando, setCreando] = React.useState(false);
  /** Las recién hechas: ninguna se vuelve a ver, así que una segunda no puede tapar a la primera. */
  const [recientes, setRecientes] = React.useState<{ token: string; nota?: string }[]>([]);
  const [verCerradas, setVerCerradas] = React.useState(false);
  const idCerradas = React.useId();
  const { abren, cerradas } = repartirLlaves(data?.items ?? [], ahora);
  return (
    <section aria-labelledby="equipo-llaves" className="max-w-[74rem]">
      <h2 id="equipo-llaves" className="font-display text-tf-title md:text-tf-display font-semibold text-balance">
        {data ? tituloLlaves(abren) : "Quién entra con llave"}
      </h2>
      <p className="text-muted-foreground mt-1 max-w-prose text-pretty">
        Una llave es una clave de API: con ella, otro programa consulta Outvey en nombre del equipo.
        {abren.length ? " Cuanto más larga, más le queda." : null}
      </p>
      {isPending ? (
        <Skeleton className="mt-4 h-40 w-full" />
      ) : error ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar las llaves"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : abren.length ? (
        <ul className="divide-divider border-divider mt-4 divide-y border-y">
          {abren.map((llave) => (
            <Fila
              key={llave.clave.id}
              llave={llave}
              organizationId={organizationId}
              onCambiada={(token, nota) => setRecientes((antes) => [...antes, { token, nota }])}
            />
          ))}
        </ul>
      ) : null}
      <div className="mt-4 space-y-4">
        {recientes.map(({ token, nota }) => (
          <SecretoNuevo
            key={token}
            secreto={token}
            onCerrar={() => setRecientes((antes) => antes.filter((otra) => otra.token !== token))}
          >
            {nota}
          </SecretoNuevo>
        ))}
        {creando ? (
          <FormularioLlave
            organizationId={organizationId}
            onCreada={(token) => {
              setRecientes((antes) => [...antes, { token }]);
              setCreando(false);
            }}
            onCerrar={() => setCreando(false)}
          />
        ) : (
          <Button variant="outline" className="bg-card h-11 md:h-10" onClick={() => setCreando(true)}>
            <Plus aria-hidden="true" />
            Crear una llave
          </Button>
        )}
        {cerradas.length ? (
          <div>
            <button
              type="button"
              aria-expanded={verCerradas}
              aria-controls={verCerradas ? idCerradas : undefined}
              onClick={() => setVerCerradas(!verCerradas)}
              className={cn(ENLACE, "diana-tactil cursor-pointer")}
            >
              {verCerradas
                ? "Ocultar las que ya no abren"
                : cerradas.length === 1
                  ? "Ver la que ya no abre"
                  : `Ver las ${formatNumber(cerradas.length)} que ya no abren`}
            </button>
            {verCerradas ? (
              <ul id={idCerradas} className="text-muted-foreground mt-2 space-y-1">
                {cerradas.map(({ id, name, is_active: activa, expires_at: caduco }) => (
                  <li key={id}>
                    {name || `Clave ${id}`}
                    {activa ? `, caducó el ${formatDate(caduco)}` : ", retirada"}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}

function Fila({
  llave: { clave, dias, urge },
  organizationId,
  onCambiada,
}: {
  llave: Llave;
  organizationId: number;
  onCambiada: (token: string, nota: string) => void;
}) {
  const [dialogo, setDialogo] = React.useState<"cambiar" | "retirar" | null>(null);
  const cerrar = (abierto: boolean) => {
    if (!abierto) setDialogo(null);
  };
  const nombre = clave.name || `Clave ${clave.id}`;
  const permisos = [...new Set((clave.scopes ?? []).map(etiquetaPermiso))];
  const queda = dias == null ? "No caduca" : dias === 1 ? "Un día" : `${formatNumber(dias)} días`;
  return (
    <li className="grid gap-x-8 gap-y-3 py-4 md:grid-cols-[minmax(0,1fr)_18rem_12rem] md:items-center">
      <div className="flex items-center">
        <Dibujo parte={dias == null ? 1 : Math.min(1, dias / 365)} urge={urge} />
        <span className="tf-tnum flex-none pl-3 font-semibold">{queda}</span>
      </div>
      <div className="min-w-0">
        <h3 className="font-semibold">{nombre}</h3>
        <p className="text-muted-foreground text-pretty">{permisos.join(", ")}</p>
        {clave.created_by_name ? (
          <p className={clave.creator_left ? "text-warning font-semibold" : "text-muted-foreground"}>
            La creó {clave.created_by_name}
            {clave.creator_left ? ", que ya no lleva el equipo" : null}
          </p>
        ) : clave.creator_left ? (
          <p className="text-warning font-semibold">Quien la creó ya no lleva el equipo</p>
        ) : null}
        <p className="text-muted-foreground">
          {clave.last_used ? `Se usó ${formatRelativeTime(clave.last_used)}` : "Sin usar todavía"}
        </p>
      </div>
      <div className="flex gap-2">
        <Button
          variant={urge ? "default" : "outline"}
          className={cn("h-11 flex-1 md:h-10", !urge && "bg-card")}
          aria-label={`Cambiar ${nombre}`}
          onClick={() => setDialogo("cambiar")}
        >
          Cambiar
        </Button>
        <Button
          variant="outline"
          className="bg-card h-11 flex-1 md:h-10"
          aria-label={`Retirar ${nombre}`}
          onClick={() => setDialogo("retirar")}
        >
          Retirar
        </Button>
        <RotarClaveDialog
          clave={clave}
          organizationId={organizationId}
          open={dialogo === "cambiar"}
          onOpenChange={cerrar}
          onRotada={onCambiada}
        />
        <RevocarClaveDialog
          clave={clave}
          organizationId={organizationId}
          open={dialogo === "retirar"}
          onOpenChange={cerrar}
        />
      </div>
    </li>
  );
}

/** El ojo, la caña y los dientes. La caña nunca baja de lo que piden los dientes: lo que queda va a partir de ahí. */
function Dibujo({ parte, urge }: { parte: number; urge: boolean }) {
  return (
    <span
      aria-hidden="true"
      ref={medidas({ width: `calc(5rem + (100% - 5rem) * ${parte.toFixed(3)})` })}
      className={cn("flex items-center", urge ? "text-warning" : "text-primary")}
    >
      <span className="size-11 flex-none rounded-full border-[11px] border-current" />
      <span className="relative h-3 min-w-0 flex-1 rounded-r-sm bg-current">
        <span className="absolute top-full right-1.5 h-3 w-2 bg-current" />
        <span className="absolute top-full right-5 h-2 w-2 bg-current" />
      </span>
    </span>
  );
}
