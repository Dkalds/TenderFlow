"use client";

/**
 * Las tareas automáticas: cuándo corrió cada una, cómo fue y lanzarla a mano.
 *
 * Lo que se sabe lo dice GitHub. Si no contesta o no está conectado, cada fila
 * sale «Sin dato» y se avisa arriba: una lista en verde afirmaría que todo corrió.
 *
 * «Lanzar» sale solo en lo que se puede repetir sin deshacer nada (lo decide la
 * API) y con la tarea parada: en marcha o desactivada, la respuesta sería un no.
 */

import { useState } from "react";
import { Aviso, Panel, PanelError, PanelTitle } from "@/components/console/panel";
import { TablaDensa } from "@/components/console/tabla-densa";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { urlHttp } from "@/lib/url-http";
import { formatDateTime } from "@/lib/utils";
import { useLanzarTarea, useTareas, type Tarea } from "../../_hooks/use-tareas";
import { RESULTADO } from "./resultado-tarea";
import { VersionesServidas } from "./versiones-servidas";

const CELDA = "px-3 py-2.5 align-top";
const LISTA = new Intl.ListFormat("es", { type: "conjunction" });

const SIN_GITHUB = {
  sin_conexion:
    "La consola no está conectada con GitHub: no se sabe cuándo corrió cada tarea y no se puede lanzar ninguna desde aquí.",
  sin_respuesta: "GitHub no responde: no se sabe cuándo corrió cada tarea. Vuelve a intentarlo en un minuto.",
};

function insignias(tarea: Tarea): { texto: string; variant: BadgeProps["variant"] }[] {
  if (!tarea.leida) return [{ texto: "Sin dato", variant: "neutral" }];
  const estados = [];
  if (tarea.deshabilitada) estados.push({ texto: "Desactivada", variant: "warning" as const });
  if (tarea.en_curso_desde) estados.push({ texto: "En marcha", variant: "info" as const });
  else if (tarea.resultado) estados.push(RESULTADO[tarea.resultado]);
  else estados.push({ texto: "Aún no ha corrido", variant: "neutral" as const });
  if (tarea.atrasada) estados.push({ texto: "Lleva demasiado sin correr", variant: "warning" as const });
  return estados;
}

/** Lo que hay que atender. Una desactivada no va a correr: su último fallo es historia. */
function Resumen({ tareas }: { tareas: Tarea[] }) {
  const nombres = (filtro: (tarea: Tarea) => boolean) =>
    LISTA.format(tareas.filter((t) => !t.deshabilitada && filtro(t)).map((t) => `«${t.nombre}»`));
  const fallidas = nombres((t) => t.resultado === "fallo");
  const atrasadas = nombres((t) => t.atrasada);
  if (!fallidas && !atrasadas) return null;
  return (
    <Aviso tone={fallidas ? "danger" : "warning"} className="mb-4">
      {fallidas && <p>Falló la última vez: {fallidas}.</p>}
      {atrasadas && <p>Lleva demasiado sin correr: {atrasadas}.</p>}
    </Aviso>
  );
}

function Cuando({ tarea }: { tarea: Tarea }) {
  const cuando = tarea.en_curso_desde ?? tarea.ultima_at;
  if (!cuando) return <span className="text-muted-foreground">—</span>;
  const texto = tarea.en_curso_desde ? `Desde el ${formatDateTime(cuando)}` : formatDateTime(cuando);
  const url = urlHttp(tarea.url);
  return (
    <>
      {url ? (
        <a href={url} target="_blank" rel="noopener noreferrer" className="hover:underline">
          {texto}
          <AvisoPestanaNueva />
        </a>
      ) : (
        texto
      )}
      {tarea.en_curso_desde && tarea.ultima_at && tarea.resultado && (
        <p className="text-muted-foreground mt-0.5">
          La anterior: {RESULTADO[tarea.resultado].texto.toLowerCase()}, {formatDateTime(tarea.ultima_at)}
        </p>
      )}
    </>
  );
}

export function TareasCard() {
  const { data, isLoading, error, refetch, isFetching } = useTareas();
  const lanzar = useLanzarTarea();
  // Una sola confirmación armada en toda la tabla.
  const [confirmando, setConfirmando] = useState<string | null>(null);

  const accion = (tarea: Tarea) => {
    if (!tarea.lanzable || !tarea.leida || tarea.deshabilitada || tarea.en_curso_desde) return null;
    if (confirmando !== tarea.workflow) {
      return (
        <Button
          variant="outline"
          size="sm"
          disabled={lanzar.isPending}
          aria-label={`Lanzar «${tarea.nombre}»`}
          onClick={() => setConfirmando(tarea.workflow)}
        >
          Lanzar
        </Button>
      );
    }
    return (
      <div className="flex flex-wrap items-center justify-end gap-1.5">
        <Button
          size="sm"
          disabled={lanzar.isPending}
          aria-label={`Confirmar: lanzar «${tarea.nombre}» ahora`}
          onClick={() => lanzar.mutate(tarea.workflow, { onSettled: () => setConfirmando(null) })}
        >
          Sí, lanzar ahora
        </Button>
        <Button variant="ghost" size="sm" onClick={() => setConfirmando(null)}>
          Cancelar
        </Button>
      </div>
    );
  };

  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="Tareas automáticas"
        hint={data ? `Lo que corre solo. Consultado el ${formatDateTime(data.consultado_at)}` : undefined}
      />
      {isLoading ? (
        <Skeleton className="h-[420px] w-full" />
      ) : error || !data ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar las tareas automáticas"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : (
        <>
          <VersionesServidas versiones={data.versiones} />
          {data.github === "ok" ? (
            <Resumen tareas={data.tareas} />
          ) : (
            <Aviso
              tone="warning"
              className="mb-4"
              action={
                data.github === "sin_respuesta" && (
                  <Button variant="outline" size="sm" disabled={isFetching} onClick={() => void refetch()}>
                    Reintentar
                  </Button>
                )
              }
            >
              {SIN_GITHUB[data.github]}
            </Aviso>
          )}
          <TablaDensa
            rotulo="Tareas automáticas y su última ejecución"
            columnas={["Tarea", "Cada cuánto", "Cómo fue", "Última vez", "Acción"]}
            derecha={["Acción"]}
            className="min-w-[860px]"
          >
            {data.tareas.map((tarea) => (
              <tr key={tarea.workflow} className="border-divider border-b last:border-0">
                <td className={CELDA}>
                  <span className="font-medium">{tarea.nombre}</span>
                  <p className="text-tf-meta text-muted-foreground mt-0.5 max-w-[60ch]">{tarea.que_hace}</p>
                </td>
                <td className={`${CELDA} text-tf-meta text-muted-foreground whitespace-nowrap`}>{tarea.cada}</td>
                <td className={CELDA}>
                  <div className="flex flex-wrap gap-1">
                    {insignias(tarea).map(({ texto, variant }) => (
                      <Badge key={texto} size="sm" variant={variant}>
                        {texto}
                      </Badge>
                    ))}
                  </div>
                </td>
                <td className={`${CELDA} tf-tnum text-tf-meta whitespace-nowrap`}>
                  <Cuando tarea={tarea} />
                </td>
                <td className={`${CELDA} text-right`}>{accion(tarea)}</td>
              </tr>
            ))}
          </TablaDensa>
          <p className="text-tf-meta text-muted-foreground mt-3 max-w-prose">
            Desde aquí solo se lanzan las que se pueden repetir sin deshacer nada. Quién lanzó cada una queda apuntado
            en Administración.
          </p>
        </>
      )}
    </Panel>
  );
}
