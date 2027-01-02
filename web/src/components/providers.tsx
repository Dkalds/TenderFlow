"use client";

import * as React from "react";
import { QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "next-themes";
import { NuqsAdapter } from "nuqs/adapters/next/app";
import { SessionProvider } from "@/lib/auth";
import {
  notifyQueryError,
  crearMutationCache,
  debeReintentar,
  retrasoDeReintento,
  type QueryFeedbackMeta,
} from "@/lib/query-feedback";
// Las constantes sueltas y no `pursuitKeys`: este módulo viaja en todas las
// rutas, `/login` incluida, y el registro entero no hace falta para dos prefijos.
import { PURSUITS_AGENDA, PURSUITS_RAIZ } from "@/lib/claves-raiz";

/**
 * Consultas que sí se vuelven a pedir al volver a la pestaña.
 *
 * El default es no hacerlo (ver `crearQueryClient`). Aquí entra sólo lo que
 * cambia por la mano de otros mientras la pestaña está en segundo plano y cuya
 * versión rancia lleva a actuar mal; todo lo demás espera a su `staleTime` o a
 * una invalidación. Son consultas por organización, pequeñas: nada que recorra
 * el histórico de licitaciones.
 *
 * Se declaran por prefijo de clave (`setQueryDefaults` casa por prefijo) y no
 * en cada hook porque es una política, igual que los reintentos: así se audita
 * en un sitio, y alcanza también a la campana, cuyo componente no es de este
 * módulo. Una opción que ponga el propio hook gana a estos defaults.
 */
const CLAVES_FRESCAS_AL_VOLVER: readonly (readonly unknown[])[] = [
  // La Agenda: plazos que vencen hoy y tareas que el equipo va cerrando. Es la
  // pantalla a la que se vuelve para saber qué toca ahora.
  PURSUITS_AGENDA,
  // La campana (`avisosKeys.all` de `lib/query-keys.ts`): su contador
  // es lo primero que se mira al volver. Su `refetchInterval` se pausa con la
  // pestaña oculta, así que sin esto el número podía llevar cinco minutos viejo.
  ["notifications"],
  // Tablero, ficha y tareas de una oportunidad: los mueven varias personas, y
  // el PATCH lleva `expected_version`. Arrastrar una tarjeta sobre un tablero
  // rancio acaba en un 409 y en deshacer el movimiento.
  [...PURSUITS_RAIZ, "list"],
  // Qué expedientes ya tienen oportunidad (Renovaciones): si otra persona
  // anticipa una renovación, la fila deja de ofrecer «Anticipar» al volver.
  [...PURSUITS_RAIZ, "licitaciones"],
  [...PURSUITS_RAIZ, "detail"],
  [...PURSUITS_RAIZ, "tasks"],
  // Dirección › Equipo: «Pasar a» manda la versión de la oferta que tiene en pantalla.
  [...PURSUITS_RAIZ, "direccion-carga"],
];

/**
 * El `QueryClient` del navegador, con la política común a todas las pantallas.
 *
 * Es una función aparte del componente para poder probar la política sin
 * montar la pila de providers entera.
 */
export function crearQueryClient(): QueryClient {
  const queryClient = new QueryClient({
    queryCache: new QueryCache({
      onError: (error, query) => notifyQueryError(error, query.meta as QueryFeedbackMeta | undefined),
    }),
    mutationCache: crearMutationCache(),
    defaultOptions: {
      queries: {
        staleTime: 5 * 60 * 1000,
        /*
         * 30 min y no los 5 de React Query. Con 5, una pantalla que se
         * abandonaba cinco minutos perdía su caché y volver a ella pintaba
         * esqueletos y relanzaba sus agregados, aunque el dato —que se
         * refresca a diario— fuera el mismo. Lo rancio lo sigue decidiendo
         * `staleTime`: esto sólo evita volver a empezar de cero.
         */
        gcTime: 30 * 60 * 1000,
        /*
         * Apagado por defecto. Cada vuelta a la pestaña relanzaba todas las
         * consultas rancias montadas —agregados sobre el histórico entero—
         * contra una API de un solo proceso. Lo que sí necesita estar al día al
         * volver lo enumera `CLAVES_FRESCAS_AL_VOLVER`.
         */
        refetchOnWindowFocus: false,
        /*
         * Política de reintentos centralizada (`lib/query-feedback.ts`), no
         * repartida hook a hook. Era `retry: 1` para todo: un 404 se pedía
         * dos veces y un arranque en frío de la API —Render free con
         * spin-down— se daba por perdido tras un único reintento inmediato.
         * Ahora solo se reintenta lo que puede cambiar de resultado (red,
         * 408, 5xx) y con backoff creciente.
         */
        retry: debeReintentar,
        retryDelay: retrasoDeReintento,
      },
      /*
       * Las mutaciones se quedan sin reintento (default de React Query): no
       * son idempotentes y repetir un POST puede duplicar un efecto.
       */
    },
  });
  for (const queryKey of CLAVES_FRESCAS_AL_VOLVER) {
    queryClient.setQueryDefaults(queryKey, { refetchOnWindowFocus: true });
  }
  return queryClient;
}

/**
 * La pila que comparten las tres superficies con sesión.
 *
 * **Aquí no va `TooltipProvider`**: lo monta `app/(dashboard)/layout.tsx`. Solo
 * el dashboard pinta tooltips, y este módulo viaja en `/login` y
 * `/restablecer-contrasena`: importar el provider traía a su First Load el
 * módulo del tooltip para no pintar ninguno (con Radix Tooltip, su popper y
 * floating-ui eran 51 662 bytes sin comprimir; el propio que lo sustituyó el
 * 2026-12-01 pesa unos pocos KB, pero la regla sigue). Un `<Tooltip>` fuera del
 * dashboard necesita su propio `TooltipProvider`, igual que en un test aislado.
 */
export function Providers({ children, nonce }: { children: React.ReactNode; nonce?: string }) {
  const [queryClient] = React.useState(crearQueryClient);
  return (
    <QueryClientProvider client={queryClient}>
      {/* `system` como default: quien no ha elegido tema sigue al del sistema
          operativo — relevante sobre todo para la superficie pública, donde el
          visitante anónimo no tiene toggle. Una elección explícita (toggle del
          menú de cuenta / paleta) se persiste y gana. Todo consumidor que
          decida algo por tema debe leer `resolvedTheme`, no `theme`: con
          default system, `theme` vale "system". */}
      <ThemeProvider attribute="class" defaultTheme="system" disableTransitionOnChange nonce={nonce}>
        <SessionProvider>
          <NuqsAdapter>{children}</NuqsAdapter>
        </SessionProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}
