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
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import { type MontajeDiferido, useMontajeDiferido } from "@/components/ui/carga-diferida";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useActiveOrganizationId } from "@/hooks/use-organization";
import { reportError } from "@/lib/report-error";
import { cn } from "@/lib/utils";
import {
  type Aviso,
  AVISOS_EN_VISTA_PREVIA,
  cambiarActivaRegla,
  idsDeAviso,
  refrescarRadarDeAviso,
  refrescarReglas,
  useAvisos,
  useMarcarLeidos,
} from "@/hooks/use-avisos";
import {
  CLASE_DISPARADOR_CAMPANA,
  ContenidoDisparadorCampana,
  etiquetaCampana,
  REFRESCO_CAMPANA_MS,
} from "./campana/disparador";
import { CLASE_FILA, FilaAviso, Secundaria } from "./campana/fila-aviso";

// «Ver todas» solo se descarga cuando alguien la abre: la campana viaja en el
// First Load de todas las pantallas.
const VerTodasSheet = dynamic(() => import("./campana/ver-todas-sheet").then((m) => m.VerTodasSheet));

export function NotificationBell(montaje: MontajeDiferido = {}) {
  const queryClient = useQueryClient();
  // El marco la monta diferida (`components/layout/menus-diferidos.tsx`).
  const { disparador, abiertoAlMontar } = useMontajeDiferido(montaje);
  const organizationId = useActiveOrganizationId();
  const [abierta, setAbierta] = React.useState(abiertoAlMontar);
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
      {/* Una ventana y no un menú: lleva un título y texto, que en un `role="menu"` no se leen.
          `modal`: «Marcar todo como leído» se va al pulsarlo, y el foco se queda dentro. */}
      <Popover modal open={abierta} onOpenChange={setAbierta}>
        {/* El botón y su recuento viven en `campana/disparador.tsx`. */}
        <PopoverTrigger ref={disparador} className={CLASE_DISPARADOR_CAMPANA} aria-label={etiquetaCampana(sinLeer)}>
          <ContenidoDisparadorCampana sinLeer={sinLeer} />
        </PopoverTrigger>
        <PopoverContent aria-label="Notificaciones" collisionPadding={8} className="w-96 max-w-[calc(100vw-1rem)]">
          <div className="mb-1 flex min-h-8 items-center justify-between gap-2 px-2">
            <h2 className="font-display text-tf-lede font-semibold">Notificaciones</h2>
            {/* Sin cerrar la ventana: lo natural tras marcar es seguir mirando. */}
            {sinLeer > 0 && <Secundaria onClick={() => marcar.mutate("todos")}>Marcar todo como leído</Secundaria>}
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
                  onCerrar={() => setAbierta(false)}
                />
              ))}
            </ul>
          )}

          {total > 0 && (
            <div className="border-divider mt-1 border-t pt-1">
              <button
                type="button"
                className={cn(CLASE_FILA, "justify-center")}
                onClick={() => {
                  setAbierta(false);
                  setVerTodas(true);
                }}
              >
                {total > AVISOS_EN_VISTA_PREVIA ? `Ver todas (${total})` : "Ver todas"}
              </button>
            </div>
          )}
        </PopoverContent>
      </Popover>
      {verTodas && (
        <VerTodasSheet
          organizationId={organizationId}
          open={verTodas}
          onOpenChange={setVerTodas}
          onSilenciarRegla={silenciarRegla}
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
