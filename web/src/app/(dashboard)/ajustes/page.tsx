"use client";

/**
 * Ajustes — un solo sitio para lo que es de uno mismo (C7.5).
 *
 * Tres de las cuatro vistas no tenían pantalla ninguna: el backend de C2 expuso
 * sesiones (C2.1), claves con tier (C2.3) y preferencias de notificación (C2.7)
 * y **nadie las consumía**. La cuarta, «datos y cuenta», vivía en `/mi-cuenta`,
 * que este espacio absorbe con la regla de siempre — consolidar no elimina: la
 * URL antigua sigue viva y redirige.
 *
 * Por eso el plan secuenció este ítem **después** de C2: un espacio de ajustes
 * creado antes habría sido una pestaña con el tema y poco más, y habría que
 * rehacerlo al llegar el contenido real.
 *
 * «Seguridad» llegó después (CU-25): el segundo factor tenía login y endpoints
 * de alta y baja, y ninguna pantalla para activarlo. Desde 2026-12 reúne todo lo
 * que abre la cuenta —contraseña, segundo factor, sesiones y aplicaciones
 * conectadas— y «Datos y cuenta» se partió en dos: quién eres (Cuenta) y tus
 * derechos sobre los datos (Privacidad).
 */

import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { SpaceShell, useSpaceView } from "@/components/layout/space-shell";
import { Skeleton } from "@/components/ui/skeleton";
import { CONSOLE_SPACES } from "@/lib/console-spaces";
import { VISTAS_FUSIONADAS } from "@/lib/space-views";

const loading = () => <Skeleton className="h-[320px] w-full rounded-xl" />;

const VIEWS: Record<string, React.ComponentType<{ ancla?: string }>> = {
  cuenta: dynamic(() => import("./_components/cuenta-view"), { loading }),
  seguridad: dynamic(() => import("./_components/seguridad-view"), { loading }),
  notificaciones: dynamic(() => import("./_components/notificaciones-view"), { loading }),
  claves: dynamic(() => import("./_components/claves-view"), { loading }),
  privacidad: dynamic(() => import("./_components/privacidad-view"), { loading }),
};

const SPACE = CONSOLE_SPACES.find((space) => space.key === "ajustes")!;

const FUSIONADAS = new Map((VISTAS_FUSIONADAS.ajustes ?? []).map((vista) => [vista.key, vista]));

export default function AjustesPage() {
  const params = useSearchParams();
  const { view, setView } = useSpaceView(SPACE);

  // `?vista=sesiones` de antes: se abre Seguridad en su sección de sesiones.
  const fusionada = FUSIONADAS.get(params.get("vista") ?? "");
  const effective = fusionada?.en ?? view;
  const View = VIEWS[effective] ?? VIEWS.cuenta;

  return (
    <SpaceShell spaceKey="ajustes" view={effective} onViewChange={setView}>
      {/* Un solo ancho para las cinco: cada vista llevaba el suyo y el contenido
          saltaba al cambiar de pestaña. */}
      <div className="mx-auto w-full max-w-3xl">
        <View ancla={fusionada?.ancla} />
      </div>
    </SpaceShell>
  );
}
