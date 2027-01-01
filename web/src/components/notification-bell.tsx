"use client";

/**
 * La campana: lo que te concierne en la organización activa.
 *
 * Solo lo tuyo (decisión de producto del 2026-10-12): alertas de tus reglas,
 * cambios en lo que sigues, menciones, tareas y plazos de tus oportunidades y
 * avisos de tu organización. Hasta entonces mezclaba contadores de mercado,
 * licitaciones en vivo por SSE y una lista de novedades que salía siempre
 * vacía; el mercado lo cubre el Resumen, y el SSE dejaba ocupada una plaza de
 * concurrencia de la API por pestaña para enseñar algo que no era de nadie.
 *
 * Abrirla **no** marca nada: cada aviso se marca al abrirlo, y «Marcar todo
 * como leído» es una acción aparte. Marcarlo todo al abrir hacía que el número
 * bajara a cero por mirar el menú, y lo que no cabía en él se perdía sin leer.
 */

import * as React from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { type MontajeDiferido, useMontajeDiferido } from "@/components/ui/carga-diferida";
import { useActiveOrganizationId } from "@/hooks/use-organization";
import { registrarEvento } from "@/lib/analytics";
import { reportError } from "@/lib/report-error";
import {
  aplazarExpediente,
  type Aviso,
  AVISOS_EN_VISTA_PREVIA,
  cambiarActivaRegla,
  deshacerAplazamiento,
  destinoDeAviso,
  detalleDeAviso,
  esDeVarias,
  idsDeAviso,
  refrescarRadarDeAviso,
  refrescarReglas,
  refrescarTriaje,
  useAvisos,
  useMarcarLeidos,
} from "@/hooks/use-avisos";
import {
  CLASE_DISPARADOR_CAMPANA,
  ContenidoDisparadorCampana,
  etiquetaCampana,
  REFRESCO_CAMPANA_MS,
} from "./campana/disparador";

// «Ver todas» solo se descarga cuando alguien la abre: la campana viaja en el
// First Load de todas las pantallas.
const VerTodasSheet = dynamic(() => import("./campana/ver-todas-sheet").then((m) => m.VerTodasSheet));

const CLASE_SECUNDARIA = "h-6 px-1.5 py-0 text-tf-micro text-muted-foreground max-md:h-8";

export function NotificationBell(montaje: MontajeDiferido = {}) {
  const queryClient = useQueryClient();
  // El marco la monta diferida (`components/layout/menus-diferidos.tsx`).
  const { disparador, abiertoAlMontar } = useMontajeDiferido(montaje);
  const organizationId = useActiveOrganizationId();
  const [verTodas, setVerTodas] = React.useState(false);
  const vistaPrevia = useAvisos(organizationId, { refetchInterval: REFRESCO_CAMPANA_MS });
  const marcar = useMarcarLeidos(organizationId);

  const avisos = vistaPrevia.data?.items ?? [];
  const sinLeer = vistaPrevia.data?.sin_leer ?? 0;
  const total = vistaPrevia.data?.total ?? 0;

  const abrir = (aviso: Aviso) => {
    refrescarRadarDeAviso(queryClient, aviso);
    if (!aviso.read) marcar.mutate({ ids: idsDeAviso(aviso) });
  };

  const silenciarRegla = (ruleId: number) => void pausarRegla(queryClient, ruleId, organizationId);

  return (
    <>
      <DropdownMenu defaultOpen={abiertoAlMontar}>
        {/* El botón y su recuento viven en `campana/disparador.tsx`. */}
        <DropdownMenuTrigger
          ref={disparador}
          className={CLASE_DISPARADOR_CAMPANA}
          aria-label={etiquetaCampana(sinLeer)}
        >
          <ContenidoDisparadorCampana sinLeer={sinLeer} />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-96 max-w-[calc(100vw-1rem)] p-2">
          <div className="mb-1 flex min-h-8 items-center justify-between gap-2 px-2">
            <h4 className="font-display text-tf-lede font-semibold">Notificaciones</h4>
            {sinLeer > 0 && (
              <DropdownMenuItem
                className={CLASE_SECUNDARIA}
                // Sin cerrar el menú: lo natural tras marcar es seguir mirando.
                onSelect={(event) => {
                  event.preventDefault();
                  marcar.mutate("todos");
                }}
              >
                Marcar todo como leído
              </DropdownMenuItem>
            )}
          </div>

          {avisos.length === 0 ? (
            <p className="text-tf-body text-muted-foreground px-2 pt-1 pb-3">
              {vistaPrevia.isError
                ? "No se pudieron cargar tus avisos."
                : "Nada por ahora. Aquí llegan las alertas de tus reglas, las menciones y los plazos de tus oportunidades."}
            </p>
          ) : (
            <ul className="space-y-0.5">
              {avisos.map((aviso) => (
                <FilaAviso
                  key={aviso.id}
                  aviso={aviso}
                  organizationId={organizationId}
                  onAbrir={abrir}
                  onSilenciarRegla={silenciarRegla}
                />
              ))}
            </ul>
          )}

          {total > 0 && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem className="text-tf-body justify-center" onSelect={() => setVerTodas(true)}>
                {total > AVISOS_EN_VISTA_PREVIA ? `Ver todas (${total})` : "Ver todas"}
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      {verTodas && (
        <VerTodasSheet
          organizationId={organizationId}
          open={verTodas}
          onOpenChange={setVerTodas}
          onSilenciarRegla={silenciarRegla}
          // La primera vez la hoja se descarga, y el menú que la abre ya no está al llegar.
          sinOrigen={() => disparador.current}
        />
      )}
    </>
  );
}

/**
 * Pone en pausa la regla de una alerta, con «Deshacer». «Ver todas» la recibe
 * como prop: un solo texto y un solo camino para la misma acción.
 */
async function pausarRegla(
  queryClient: ReturnType<typeof useQueryClient>,
  ruleId: number,
  organizationId: ReturnType<typeof useActiveOrganizationId>,
) {
  try {
    const resultado = await cambiarActivaRegla(ruleId, false, organizationId);
    if (resultado === "baja") {
      void refrescarReglas(queryClient);
      toast("Ya no recibes avisos de esta regla de equipo");
      return;
    }
    if (resultado === "no_existe") {
      toast.error("Esa regla ya no existe");
      return;
    }
    if (resultado === "sin_cambio") {
      toast("La regla ya estaba en pausa");
      return;
    }
  } catch (err) {
    reportError("NotificationBell.silenciarRegla", err);
    toast.error("No se pudo poner la regla en pausa");
    return;
  }
  void refrescarReglas(queryClient);
  toast("Regla en pausa: deja de avisarte", {
    action: {
      label: "Deshacer",
      onClick: () =>
        void cambiarActivaRegla(ruleId, true, organizationId)
          .then(() => refrescarReglas(queryClient))
          .catch((err: unknown) => reportError("NotificationBell.reactivarRegla", err)),
    },
  });
}

function FilaAviso({
  aviso,
  organizationId,
  onAbrir,
  onSilenciarRegla,
}: {
  aviso: Aviso;
  organizationId: ReturnType<typeof useActiveOrganizationId>;
  onAbrir: (aviso: Aviso) => void;
  onSilenciarRegla: (ruleId: number) => void;
}) {
  const queryClient = useQueryClient();
  const destino = destinoDeAviso(aviso);
  const titulo = aviso.title ?? aviso.type;
  const detalle = detalleDeAviso(aviso);
  // Aplazar es de una licitación: un aviso de varias se decide en el Radar.
  const expediente = esDeVarias(aviso) ? null : aviso.licitacion_id;

  // F5.6 — silenciar y posponer el expediente (`aplazarExpediente`).
  const aplazar = async (idExterno: string, accion: "silenciar" | "posponer", dias: number) => {
    try {
      await aplazarExpediente(idExterno, accion, dias, organizationId);
    } catch (err) {
      reportError("NotificationBell.aplazar", err);
      toast.error("No se pudo aplazar el expediente");
      return;
    }
    registrarEvento("radar_triaje", { accion });
    void refrescarTriaje(queryClient);
    toast(accion === "silenciar" ? `Silenciada ${dias} días` : `Te lo recordamos en ${dias} días`, {
      action: {
        label: "Deshacer",
        onClick: () =>
          void deshacerAplazamiento(idExterno, organizationId)
            .then(() => refrescarTriaje(queryClient))
            .catch((err: unknown) => reportError("NotificationBell.deshacer", err)),
      },
    });
  };

  const contenido = (
    <span className="group/aviso flex min-w-0 items-start gap-2" data-leido={aviso.read || undefined}>
      {/* Leído también guarda el hueco: los títulos quedan en la misma vertical. */}
      <span className="bg-primary mt-1.5 size-1.5 shrink-0 rounded-full group-data-leido/aviso:invisible" aria-hidden />
      <span className="min-w-0">
        <span className="block truncate font-medium group-data-leido/aviso:font-normal">{titulo}</span>
        {!aviso.read && <span className="sr-only">{" (sin leer)"}</span>}
        {detalle && <span className="text-tf-micro text-muted-foreground block truncate">{detalle}</span>}
      </span>
    </span>
  );

  return (
    <li className="flex flex-col">
      {destino ? (
        // `menuitem` y no un enlace suelto: dentro del menú el teclado se mueve
        // con las flechas. Abrirlo lo marca como leído, a él solo.
        <DropdownMenuItem asChild className="text-tf-body" onSelect={() => onAbrir(aviso)}>
          <Link href={destino}>{contenido}</Link>
        </DropdownMenuItem>
      ) : (
        <DropdownMenuItem
          className="text-tf-body"
          aria-label={aviso.read ? titulo : `Marcar como leído: ${titulo}`}
          onSelect={(event) => {
            event.preventDefault();
            onAbrir(aviso);
          }}
        >
          {contenido}
        </DropdownMenuItem>
      )}
      {(expediente || aviso.rule_id != null) && (
        <div className="flex flex-wrap gap-1 pl-5">
          {expediente && (
            <>
              <DropdownMenuItem
                className={CLASE_SECUNDARIA}
                aria-label={`Silenciar 30 días: ${titulo}`}
                onSelect={() => void aplazar(expediente, "silenciar", 30)}
              >
                Silenciar 30 días
              </DropdownMenuItem>
              <DropdownMenuItem
                className={CLASE_SECUNDARIA}
                aria-label={`Posponer 7 días: ${titulo}`}
                onSelect={() => void aplazar(expediente, "posponer", 7)}
              >
                Posponer 7 días
              </DropdownMenuItem>
            </>
          )}
          {aviso.rule_id != null && (
            <DropdownMenuItem
              className={CLASE_SECUNDARIA}
              aria-label={`Silenciar esta regla: ${titulo}`}
              onSelect={() => onSilenciarRegla(aviso.rule_id!)}
            >
              Silenciar esta regla
            </DropdownMenuItem>
          )}
        </div>
      )}
    </li>
  );
}
