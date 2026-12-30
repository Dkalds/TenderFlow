import type { Metadata, Viewport } from "next";
import { SuperficiePrivada } from "@/components/layout/superficie-privada";
import { ConnectionBanner } from "@/components/connection-banner";
import { ConsoleFrame } from "@/components/layout/console-frame";
import { FichaFlotanteDiferida, OverlaysDashboard } from "@/components/layout/overlays-dashboard";
import { CorreoTelemetry } from "@/components/correo-telemetry";
import { OAuthLoginTelemetry } from "@/components/oauth-login-telemetry";
import { TooltipProvider } from "@/components/ui/tooltip";

export const dynamic = "force-dynamic";

/**
 * Nada del dashboard se indexa. Hoy es redundante con el default de
 * `app/layout.tsx`, pero declararlo aquí hace que la privacidad del producto no
 * dependa de un default heredado que la superficie pública tendrá que revertir.
 */
export const metadata: Metadata = {
  robots: { index: false, follow: false },
};

/**
 * La consola pinta hasta los bordes del móvil (`viewport-fit=cover`) y aparta
 * ella misma lo que la muesca o el indicador de inicio taparían: los rellenos
 * `safe-area-inset-*` del marco (`console-frame.tsx`) y de la barra inferior
 * (`barra-inferior.tsx`). Sin `cover` esos `env()` valen cero y, instalada como
 * app (`manifest.ts`, `standalone`), la barra inferior quedaba bajo el
 * indicador. El resto se hereda de `app/layout.tsx`, menos el color de la barra
 * del navegador: aquí es el del marco (`--rail`), que es lo que toca con ella.
 */
export const viewport: Viewport = {
  viewportFit: "cover",
  themeColor: "#0C2C25",
};

/**
 * Layout del dashboard. El marco vive en `ConsoleFrame` (cliente: necesita la
 * ruta activa para decidir entre superficie de consola y cromo heredado); aquí
 * quedan los overlays propios del dashboard y la directiva de render dinámico.
 *
 * Los providers, el `Toaster` y la región viva —y la
 * lectura del nonce de la CSP que exigen— los monta `SuperficiePrivada`, la
 * misma pieza que usan `/login` y `/restablecer-contrasena`. Estaban en el
 * layout raíz, donde los heredaba también la superficie pública (una landing
 * cargando react-query y disparando un `GET /auth/me` por visita anónima), y
 * después copiados a mano en los tres layouts privados.
 *
 * `TooltipProvider` es lo único de esa pila que monta este layout y no
 * `SuperficiePrivada`: solo el dashboard pinta tooltips, y en la pila común
 * metía el módulo del tooltip en el First Load de `/login` y
 * `/restablecer-contrasena` (ver `components/providers.tsx`). Envuelve todo lo
 * que pinta el dashboard, el marco y los overlays incluidos.
 */
export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return (
    <SuperficiePrivada>
      <TooltipProvider>
        <OAuthLoginTelemetry />
        <CorreoTelemetry />
        {/* Dentro de `Providers`: lee el caché de React Query para saber si hay
            reintentos en vuelo (arranque en frío de la API). */}
        <ConnectionBanner />
        {/* La ficha de una licitación (`?ver=`) va en el marco, no en los
            overlays: anclada, desplaza la pantalla en vez de taparla. */}
        <ConsoleFrame lateral={<FichaFlotanteDiferida />}>{children}</ConsoleFrame>
        {/* Paleta, asistente, bandeja de comparación (F2.8: los expedientes
            marcados siguen a mano al cambiar de pantalla) y ayuda de atajos.
            Cerrados al entrar, así que se descargan la primera vez que se abren:
            ver `overlays-dashboard.tsx`. */}
        <OverlaysDashboard />
      </TooltipProvider>
    </SuperficiePrivada>
  );
}
