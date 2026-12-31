"use client";

/**
 * Qué falla ahora, desde cuándo y qué hacer, según el último chequeo guardado.
 *
 * El chequeo corre fuera de la API, así que la tarjeta dice siempre de cuándo es
 * lo que enseña: un «ningún aviso» de anteayer no es un «todo bien». Lo que se
 * avisó por correo va plegado debajo, y solo asoma fuera lo que no salió.
 */

import { Aviso, EnlaceIr, Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { TablaDensa } from "@/components/console/tabla-densa";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import type { Schemas } from "@/lib/api-types";
import { SPACE_VIEWS } from "@/lib/space-views";
import { formatDateTime, formatNumber, formatRelativeTime } from "@/lib/utils";
import { useAvisos } from "../../_hooks/use-avisos";

type AvisoVivo = Schemas["AvisoVivo"];
type AvisoEnviado = Schemas["AvisoEnviado"];
type Chip = { texto: string; variant: BadgeProps["variant"] };

const GRAVEDAD: Record<AvisoVivo["gravedad"], Chip> = {
  critica: { texto: "Crítico", variant: "destructive" },
  importante: { texto: "Importante", variant: "warning" },
  leve: { texto: "Leve", variant: "neutral" },
};

const CORREO: Record<AvisoEnviado["correo"], Chip> = {
  enviado: { texto: "Enviado", variant: "neutral" },
  fallido: { texto: "No salió", variant: "destructive" },
  callado: { texto: "Repetido, sin correo", variant: "neutral" },
};

const CELDA = "px-3 py-2 align-top";

/** Esos avisos salen de pasos sin acceso a la base, que no pueden dejar rastro. */
const FUERA_DE_LA_LISTA =
  "Lo que avisa directamente GitHub Actions, como un fallo al publicar una versión o uno de seguridad, no sale aquí.";

/** «Ver en Ejecuciones»: el enlace dice a qué pestaña lleva. */
function destino(enlace: string): string {
  const vista = new URLSearchParams(enlace.split("?")[1]).get("vista");
  return SPACE_VIEWS.ops.find((v) => v.key === vista)?.label ?? "Ops";
}

function FilaAviso({ aviso }: { aviso: AvisoVivo }) {
  const gravedad = GRAVEDAD[aviso.gravedad];
  return (
    <li className="flex items-start gap-3 py-3 first:pt-0 last:pb-0 max-md:flex-col max-md:gap-1.5">
      <div className="flex-none md:w-24">
        <Badge variant={gravedad.variant} size="sm">
          {gravedad.texto}
        </Badge>
      </div>
      <div className="min-w-0 flex-1">
        <p className="text-tf-body font-medium break-words">{aviso.titulo}</p>
        <p className="text-tf-meta text-muted-foreground mt-0.5 max-w-[80ch]">
          {aviso.que_hacer ??
            "Este aviso todavía no tiene explicación aquí. El detalle está en la última ejecución de «Revisar el sistema», en Ejecuciones."}
        </p>
        <p className="text-tf-meta text-muted-foreground mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="tf-tnum">
            Detectado {formatRelativeTime(aviso.desde)} ({formatDateTime(aviso.desde)})
          </span>
          {aviso.enlace && <EnlaceIr href={aviso.enlace}>Ver en {destino(aviso.enlace)}</EnlaceIr>}
        </p>
      </div>
    </li>
  );
}

function Avisados({ enviados, dias }: { enviados: AvisoEnviado[]; dias: number }) {
  const fallidos = enviados.filter((aviso) => aviso.correo === "fallido").length;
  if (enviados.length === 0) {
    return (
      <p className="text-tf-meta text-muted-foreground">
        No consta ningún aviso por correo en los últimos {dias} días. {FUERA_DE_LA_LISTA}
      </p>
    );
  }
  return (
    <details>
      <summary className="text-tf-body hover:text-primary min-h-6 cursor-pointer content-center font-medium select-none max-md:min-h-8">
        Avisado por correo en los últimos {dias} días ({formatNumber(enviados.length)})
        {fallidos > 0 && (
          <span className="text-destructive">
            {" · "}
            {fallidos === 1 ? "1 no salió" : `${formatNumber(fallidos)} no salieron`}
          </span>
        )}
      </summary>
      <TablaDensa
        rotulo="Avisos mandados por correo"
        columnas={["Aviso", "Veces", "Última vez", "Correo"]}
        derecha={["Veces"]}
        className="mt-2 min-w-[640px] [&_:is(td,th):first-child]:pl-0"
      >
        {enviados.map((aviso) => (
          <tr key={aviso.titulo} className="border-divider border-b last:border-0">
            <td className={CELDA}>
              {aviso.titulo}
              {aviso.veces > 1 && (
                <span className="tf-tnum text-tf-meta text-muted-foreground block">
                  Desde el {formatDateTime(aviso.primera)}
                </span>
              )}
            </td>
            <td className={`${CELDA} tf-tnum text-right`}>{formatNumber(aviso.veces)}</td>
            <td className={`${CELDA} tf-tnum text-tf-meta text-muted-foreground whitespace-nowrap`}>
              {formatDateTime(aviso.ultima)}
            </td>
            <td className={CELDA}>
              <Badge variant={CORREO[aviso.correo].variant} size="sm">
                {CORREO[aviso.correo].texto}
              </Badge>
            </td>
          </tr>
        ))}
      </TablaDensa>
      <p className="text-tf-meta text-muted-foreground mt-2">{FUERA_DE_LA_LISTA}</p>
    </details>
  );
}

export function AvisosCard() {
  const { data, isLoading, error, refetch } = useAvisos();
  const chequeo = data?.chequeo;

  return (
    <Panel>
      <PanelTitle
        title="Avisos"
        as="h2"
        hint={chequeo ? `Comprobado ${formatRelativeTime(chequeo.comprobado_at)}` : undefined}
      />
      {isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : !data ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar los avisos"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : (
        <div className="space-y-4">
          {!chequeo ? (
            <PanelEmpty
              size="linea"
              title="El chequeo aún no ha corrido"
              hint="No se sabe si algo falla. Corre cada seis horas y después de cada carga de datos."
            />
          ) : (
            <>
              {chequeo.viejo && (
                <Aviso tone="warning" title={`El último chequeo es de ${formatRelativeTime(chequeo.comprobado_at)}`}>
                  Se repite cada seis horas, así que lo de abajo puede no ser lo de ahora. Lanza «Revisar el sistema» en
                  Ejecuciones.
                </Aviso>
              )}
              {chequeo.parcial && (
                <Aviso tone="warning" title="Parte del chequeo no se pudo hacer">
                  Puede haber fallos que no salen aquí.
                </Aviso>
              )}
              {chequeo.avisos.length > 0 ? (
                <ul className="divide-divider divide-y" aria-label="Avisos del último chequeo">
                  {chequeo.avisos.map((aviso) => (
                    <FilaAviso key={`${aviso.codigo} ${aviso.titulo}`} aviso={aviso} />
                  ))}
                </ul>
              ) : (
                <PanelEmpty size="linea" title="El último chequeo no encontró ningún fallo" />
              )}
            </>
          )}
          <Avisados enviados={data.enviados} dias={data.ventana_dias} />
        </div>
      )}
    </Panel>
  );
}
