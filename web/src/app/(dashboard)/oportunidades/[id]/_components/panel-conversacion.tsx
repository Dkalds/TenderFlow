"use client";

import * as React from "react";
import { PanelTabs, panelDePestana } from "@/components/console/panel-tabs";
import { PursuitActivity } from "@/components/pursuits/pursuit-activity";
import { PursuitCommentsThread } from "@/components/pursuits/pursuit-comments";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { useOrganizationMembers } from "@/hooks/use-organization";
import { usePursuitKit } from "@/hooks/use-pursuit-kit";
import type { Pursuit } from "@/hooks/use-pursuits";

/** Los nombres que el historial no guarda: quién fue y qué documento era. */
function Historial({ pursuit }: { pursuit: Pursuit }) {
  const miembros = useOrganizationMembers(pursuit.organization_id).data ?? [];
  const kit = usePursuitKit(pursuit.id).data;
  const kitNombres = React.useMemo(() => new Map((kit?.items ?? []).map((item) => [item.clave, item.nombre])), [kit]);
  return <PursuitActivity events={pursuit.events} miembros={miembros} kitNombres={kitNombres} />;
}

/** Lo que dice el equipo y lo que ha ido cambiando, encima de la vista que se esté mirando. */
export function PanelConversacion({
  pursuit,
  volverA,
  onCerrar,
}: {
  pursuit: Pursuit;
  /** El id del botón que lo abre: también cuando se llegó con el enlace de un aviso. */
  volverA: string;
  onCerrar: () => void;
}) {
  const [parte, setParte] = React.useState<"mensajes" | "historial">("mensajes");
  return (
    <Sheet open onOpenChange={(abierta) => !abierta && onCerrar()}>
      <SheetContent
        className="flex w-full flex-col gap-0 p-0 sm:max-w-md"
        onCloseAutoFocus={(evento) => {
          evento.preventDefault();
          document.getElementById(volverA)?.focus();
        }}
      >
        <SheetHeader className="flex-none px-4 pt-4 pb-2 text-left">
          <SheetTitle className="font-display text-tf-title pr-8 font-semibold">Conversación e historial</SheetTitle>
          <SheetDescription className="text-tf-meta">
            {[pursuit.tender_organo, pursuit.licitacion_id].filter(Boolean).join(" · ")}
          </SheetDescription>
        </SheetHeader>
        <PanelTabs
          label="Conversación e historial"
          idBase="conversacion"
          value={parte}
          onChange={setParte}
          tabs={[
            { key: "mensajes", label: "Mensajes", badge: pursuit.comments_count || undefined },
            { key: "historial", label: "Historial" },
          ]}
          className="flex-none px-4"
        />
        <div {...panelDePestana("conversacion", parte)} className="flex min-h-0 flex-1 flex-col">
          {parte === "mensajes" ? (
            <PursuitCommentsThread pursuitId={pursuit.id} className="min-h-0 flex-1 px-4 pt-2 pb-4" />
          ) : (
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
              <Historial pursuit={pursuit} />
            </div>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
