"use client";

import { Suspense } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import { ConsoleRail } from "@/components/layout/console-rail";
import { BarraInferior } from "@/components/layout/barra-inferior";
import { ScopeBar } from "@/components/layout/scope-bar";
import { DashboardShell } from "@/components/layout/dashboard-shell";
import { ScrollEdgeProvider } from "@/components/layout/scroll-edge";
import { pideHistorico } from "@/lib/modo-licitaciones";

/**
 * La barra de ámbito, menos en las dos pantallas que se filtran en su propia banda, donde
 * van también el buscador y la campana: lo que está en plazo de Licitaciones y Mercado.
 */
function BarraDeAmbito() {
  const ruta = usePathname();
  const search = useSearchParams();
  const enSuBanda = ruta === "/mercado" || (ruta === "/detalle" && !pideHistorico((param) => search.get(param)));
  return enSuBanda ? null : <ScopeBar />;
}

/**
 * Marco del dashboard — rail de 92 px (icono y nombre de cada espacio) + barra
 * de ámbito de 52 px.
 *
 * Antes se apilaban seis bandas de cromo antes de la primera fila de dato
 * (TopNav + KpiBar + FilterBar + Breadcrumb + PageTabs + PageHeader). Ahora
 * son dos, y ninguna capacidad se ha perdido por el camino:
 *
 * - La navegación de la sidebar vive en el rail (`console-rail.tsx`), que
 *   cubre los 14 espacios.
 * - Buscar (⌘K), exportar, notificaciones, densidad, tema, organización activa
 *   y cerrar sesión — todo lo que estaba en el TopNav — vive en la barra de
 *   ámbito y en el menú de cuenta del rail.
 * - Los filtros globales son ahora el objeto de ámbito (`scope-bar.tsx`), con
 *   el mismo contrato por página y los mismos seis controles.
 *
 * La rama de cromo heredado (KPI bar + breadcrumb + pestañas de sección) se
 * retiró al quedar construidos los 14 espacios (`BUILT_SPACE_ROUTES`): toda
 * ruta renderizable es superficie de consola — las heredadas redirigen por
 * `next.config` a su `?vista=` y nunca llegan a pintar cromo.
 *
 * Por debajo de `md` el rail no existe: arriba va la barra móvil (48px, la
 * marca, buscar, campana y cuenta), que se apila **encima** de la columna, y
 * abajo la barra inferior (`barra-inferior.tsx`), con la navegación entre
 * espacios al alcance del pulgar. El marco era una fila en todos los anchos,
 * así que la barra quedaba como una columna de ~181px a la izquierda y el
 * contenido se quedaba con ~194px de los 375 de un móvil.
 *
 * El marco mide la pantalla y el que se desplaza es `#main-content`, que se
 * queda con el alto que deja el cromo: las pantallas miden `h-full` y no
 * descuentan nada a mano. Antes el marco solo tenía alto mínimo, así que
 * `#main-content` crecía con su contenido y lo que se desplazaba era el
 * documento; cada pantalla medía `100vh` menos el cromo que conocía (52px,
 * luego una variable `--alto-cromo`), y lo que la cuenta no sabía alargaba el
 * documento: la franja de primer uso del ámbito (`ambito-intro.tsx`), 84px a
 * 1366×768 en toda pantalla con ámbito, y en móvil la barra superior, 48px.
 *
 * `h-dvh` y no `h-screen`: en iOS Safari `100vh` es el alto con la barra de
 * direcciones recogida, así que el marco sobresalía por debajo y el final de
 * `#main-content` quedaba tapado hasta que el usuario desplazaba el documento.
 *
 * `lateral` es una columna más del marco, a la derecha de la pantalla: cuando
 * existe, la pantalla se estrecha y le deja sitio en vez de quedarse debajo.
 * Es donde se ancla la ficha de una licitación (`ficha-flotante.tsx`).
 */
export function ConsoleFrame({ children, lateral }: { children: React.ReactNode; lateral?: React.ReactNode }) {
  return (
    // El proveedor del borde de scroll envuelve el marco entero porque el
    // contenedor que scrollea (`DashboardShell`) y el cromo que dibuja el borde
    // (rail móvil y barra de ámbito) son hermanos, no antepasados.
    <ScrollEdgeProvider>
      {/* `text-tf-body`: el texto sin clase de la consola hereda el paso de
          la escala y no el tamaño del `body`, que es el de la superficie
          pública. Va en el marco que ya existía, no en un div nuevo que
          rompería la cadena de alturas. Los rellenos laterales son los de la
          muesca con el móvil apaisado (`viewport-fit=cover`, en el layout). */}
      <div className="bg-background text-tf-body text-foreground flex h-dvh flex-col pr-[env(safe-area-inset-right)] pl-[env(safe-area-inset-left)] md:flex-row">
        <ConsoleRail />

        {/* `min-h-0`: apilada bajo la barra móvil, la columna es un hijo flex
            del marco en su eje y no encogería por debajo de su contenido: una
            página larga estiraría el marco y volvería a desplazar el documento.
            `relative`: en el Resumen la barra de ámbito flota sobre el mapa, y
            transparente. Con el fondo del mapa también detrás, sus letras claras
            nunca quedan sobre el claro del marco. */}
        <div className="has-[[data-carta]]:bg-rail relative flex min-h-0 min-w-0 flex-1 flex-col">
          {/* El hueco de carga tampoco lleva borde: el estado inicial es "en el
              tope", y ahí no hay nada debajo que separar. */}
          <Suspense fallback={<div className="h-[52px] flex-none" />}>
            <BarraDeAmbito />
          </Suspense>

          {/* La pantalla gobierna su propio espacio, sin contenedor centrado ni
              relleno — la tabla llega hasta el borde. */}
          <DashboardShell>
            <Suspense fallback={null}>{children}</Suspense>
          </DashboardShell>
        </div>

        {lateral}

        <BarraInferior />
      </div>
    </ScrollEdgeProvider>
  );
}
