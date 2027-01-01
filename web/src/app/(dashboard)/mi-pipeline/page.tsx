"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { useRouter, useSearchParams } from "next/navigation";
import { SpaceShell, useSpaceView } from "@/components/layout/space-shell";
import { VistaEsqueleto } from "@/components/layout/space-shell-esqueleto";
import { CONSOLE_SPACES } from "@/lib/console-spaces";
import { VISTAS_FUSIONADAS } from "@/lib/space-views";
import { AgendaEsqueleto } from "./_components/agenda-esqueleto";

/**
 * Agenda (`/mi-pipeline`) — lo que viene, en dos pestañas.
 *
 * **Pendiente** es lo que ya te pide algo: oportunidades con plazo, tareas,
 * avisos sin revisar y renovaciones que tocan, con la fusión y el orden en la
 * API. **Renovaciones** son los contratos del mercado que vencen, sean de quien
 * sean. Hasta 2026-12-31 la segunda estaba en Mercado, y quien buscaba «qué
 * vence» tenía dos sitios que parecían decir lo mismo.
 *
 * El `key`/slug `mi-pipeline` se conserva: cambiarlo rompería marcadores, el
 * redirect 308 de `/pipeline-alertas` y la serie histórica de
 * `espacio_abierto`.
 */

// Los mismos esqueletos que pinta `loading.tsx` de la ruta: la vista aparece
// donde estaba, sin un segundo salto al llegar su chunk.
const VIEWS: Record<string, React.ComponentType> = {
  agenda: dynamic(() => import("./_components/agenda-view"), { loading: () => <AgendaEsqueleto /> }),
  renovaciones: dynamic(() => import("./_components/renovaciones-view"), { loading: () => <VistaEsqueleto /> }),
};

// Diferido como la vista: con él, su petición y su capa entrarían en el primer JS.
const CalendarioSuscripcion = dynamic(() =>
  import("@/components/pursuits/calendario-suscripcion").then((modulo) => modulo.CalendarioSuscripcion),
);

/** `?vista=` heredados que se abren aquí con otro nombre: `pipeline` y `horizonte`. */
const FUSIONADAS = new Map((VISTAS_FUSIONADAS["mi-pipeline"] ?? []).map((vista) => [vista.key, vista.en]));

/**
 * `?vista=` heredados cuya vista vive hoy en **otro** espacio. Se **sustituye**
 * el valor y se conserva el resto de la query (ámbito, filtros, `origen`), que es
 * lo que un enlace guardado espera encontrar al llegar.
 */
const VISTAS_REUBICADAS: Record<string, { espacio: string; vista: string }> = {
  embudo: { espacio: "oportunidades", vista: "rendimiento" },
  cartera: { espacio: "oportunidades", vista: "cartera" },
};

const SPACE = CONSOLE_SPACES.find((space) => space.key === "mi-pipeline")!;

export default function MiPipelinePage() {
  const params = useSearchParams();
  const router = useRouter();
  const { view, setView } = useSpaceView(SPACE);
  const requested = params.get("vista");
  const reubicada = requested ? VISTAS_REUBICADAS[requested] : undefined;

  React.useEffect(() => {
    if (!reubicada) return;
    const search = new URLSearchParams(params.toString());
    search.set("vista", reubicada.vista);
    // `replace`, no `push`: el marcador viejo no merece una entrada de
    // historial que devuelva a una URL que vuelve a reenviar.
    router.replace(`/${reubicada.espacio}?${search.toString()}`);
  }, [params, reubicada, router]);

  const effective = FUSIONADAS.get(requested ?? "") ?? view;
  const View = VIEWS[effective] ?? VIEWS.agenda;

  return (
    <SpaceShell
      spaceKey="mi-pipeline"
      view={effective}
      onViewChange={setView}
      marco
      // Pendiente abre con su propia banda y pone ella el relleno de la lista.
      bleed={effective !== "renovaciones"}
      // El calendario suscrito lleva tus plazos, no los contratos del mercado.
      actions={!reubicada && effective === "agenda" && <CalendarioSuscripcion />}
    >
      {/* Mientras se reenvía no se monta la agenda: pediría sus datos para una
          pantalla que se va a ir en el siguiente tick. */}
      {reubicada ? <AgendaEsqueleto /> : <View />}
    </SpaceShell>
  );
}
