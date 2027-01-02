"use client";

/**
 * Avisos: qué te interrumpe, qué espera al resumen y qué se queda en la app.
 *
 * Arriba, lo que estos ajustes te habrían mandado en dos semanas; al tocar uno
 * se guarda y el dibujo cambia con él. Un ajuste que nadie ha tocado se pinta
 * con el defecto que manda la API: como «Nada» sería mentir, porque ese aviso sí
 * llega.
 */

import * as React from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Aviso, Panel, PanelError } from "@/components/console/panel";
import { FraseBanda } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import { Skeleton } from "@/components/ui/skeleton";
import { useGuardarEntrega, useGuardarPreferencias, usePreferencias } from "@/hooks/use-ajustes";
import type { NotificationPreference, NotificationPreferencesResult } from "@/lib/api-types";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { cn, daysLeft } from "@/lib/utils";
import { useRepaso } from "../../_hooks/use-avisos-perfil";
import { type Entrega, fraseDeAvisos, type Repaso } from "../../_lib/avisos";
import { DosSemanas } from "./dos-semanas";
import { EsteDispositivo } from "./este-dispositivo";
import { EnviosDelEquipo, LoDemas } from "./lo-demas";
import { LoNuevo, Resumen } from "./lo-nuevo";
import { Pausar, TusAlertas, useCompaneros } from "./pausar";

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

function Banda({
  repaso,
  fallo,
  entrega,
}: {
  repaso: Repaso | undefined;
  fallo: boolean;
  entrega: Entrega | undefined;
}) {
  const companeros = useCompaneros();
  const relevo = companeros.find(({ id }) => id === String(entrega?.relevo_user_id))?.nombre ?? null;
  const frase = repaso ? fraseDeAvisos(repaso) : { primera: fallo ? "Tus avisos." : "Repasando tus avisos." };
  return (
    <div className={cn(MARCO, "overflow-hidden")}>
      <div className="px-4 pt-5 pb-6 md:px-7">
        <FraseBanda {...frase} />
        {repaso && (
          <p className="text-tf-body text-rail-foreground mt-3 max-w-[66ch] text-pretty">
            {repaso.total === 0 ? (
              <>
                En las dos últimas semanas no ha salido ninguna que sea para ti. Lo decide lo que has puesto en{" "}
                <Link href="/mi-perfil" className="font-semibold underline underline-offset-2">
                  Qué busco
                </Link>
                .
              </>
            ) : (
              "Es lo que te habría llegado de tu perfil en las dos últimas semanas."
            )}
          </p>
        )}
      </div>
      {!fallo && (
        <DosSemanas repaso={repaso} pausa={Math.max(0, daysLeft(entrega?.pausa_hasta) ?? 0)} relevo={relevo} />
      )}
    </div>
  );
}

function Tarjetas({ prefs, repaso }: { prefs: NotificationPreferencesResult; repaso: Repaso | undefined }) {
  const preferencias = useGuardarPreferencias();
  const guardarEntrega = useGuardarEntrega();
  const entrega: Entrega = prefs.entrega ?? {};

  const guardar = (cambios: NotificationPreference[]) => {
    if (cambios.length > 0) preferencias.mutate(cambios);
  };
  const cambiarEntrega = (cambios: Partial<Entrega>) => {
    const nueva = { ...entrega, ...cambios };
    // La API pide una hora: a las ocho si nunca se ha elegido.
    guardarEntrega.mutate({ ...nueva, resumen_hora: nueva.resumen_hora ?? 8 });
  };

  return (
    <div className="grid items-start gap-3 lg:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.12fr)_23rem]">
      <div className="min-w-0 space-y-3">
        <LoNuevo prefs={prefs} repaso={repaso} onGuardar={guardar} />
        <Resumen entrega={entrega} onGuardar={cambiarEntrega} />
      </div>
      <div className="min-w-0 space-y-3">
        <LoDemas prefs={prefs} onGuardar={guardar} />
        <EnviosDelEquipo prefs={prefs} onGuardar={guardar} />
      </div>
      <div className="grid min-w-0 items-start gap-3 lg:max-xl:col-span-2 lg:max-xl:grid-cols-2">
        <Pausar entrega={entrega} onGuardar={cambiarEntrega} />
        <TusAlertas />
      </div>
    </div>
  );
}

export default function AvisosView() {
  const prefs = usePreferencias();
  const repaso = useRepaso();
  return (
    <div className="h-full overflow-y-auto">
      <Banda repaso={repaso.data} fallo={repaso.error !== null && !repaso.data} entrega={prefs.data?.entrega} />
      <div className="space-y-3 px-4 py-4 md:px-6">
        <AvisoDeBaja />
        {repaso.error && (
          <Panel>
            <PanelError
              variant="inline"
              title="No se pudo repasar lo que te habría llegado"
              error={repaso.error}
              onRetry={() => void repaso.refetch()}
            />
          </Panel>
        )}
        {prefs.data?.push_clave_publica && <EsteDispositivo clavePublica={prefs.data.push_clave_publica} />}
        {prefs.data ? (
          <Tarjetas prefs={prefs.data} repaso={repaso.data} />
        ) : prefs.error ? (
          <Panel>
            <PanelError
              variant="inline"
              title="No se pudieron cargar tus preferencias"
              error={prefs.error}
              onRetry={() => void prefs.refetch()}
            />
          </Panel>
        ) : (
          <div aria-busy="true" className="grid gap-3 lg:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-72 w-full rounded-xl" />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
