"use client";

import dynamic from "next/dynamic";
import { useSyncExternalStore } from "react";
import {
  ambitoIntroVista,
  ambitoIntroVistaEnServidor,
  suscribirAmbitoIntro,
} from "@/components/onboarding/ambito-intro";
import { estaDescartado, estaDescartadoEnServidor, suscribirDescarte } from "@/components/onboarding/descarte";
import { debeMostrarse, derivarPasos, progresoDe, type Progreso } from "@/components/onboarding/pasos";
import { useSenalesOnboarding } from "@/hooks/use-estado-onboarding";
import { useOrganizacionPersonal, useRolActivo } from "@/hooks/use-organization";

/** Retira la franja del marco (`layout/ambito-intro.tsx`) mientras no se sabe si la banda va arriba, o llega. */
const FranjaEnEspera = () => <span hidden data-slot="ambito-en-pasos" />;

const BandaPrimerosPasos = dynamic(() => import("./primeros-pasos-banda").then((m) => m.BandaPrimerosPasos), {
  loading: FranjaEnEspera,
});

/**
 * Primeros pasos — la banda que le faltaba a la entrada.
 *
 * No es un tour, ni un modal, ni un carrusel: el repo tiene un presupuesto de
 * movimiento explícito (`docs/frontend-motion.md`) y una cultura de densidad.
 * Solo se carga la búsqueda si todavía no hay oportunidades.
 *
 * Lo que la hace distinta de un cartel de bienvenida es que **se apaga sola**:
 * el estado sale de la API (`components/onboarding/pasos.ts` documenta de dónde
 * exactamente), de modo que en cuanto los tres pasos están hechos la banda deja
 * de renderizarse, y un usuario veterano no la ve nunca. Mientras se comprueba
 * tampoco aparece: entrar tarde es mejor que abrir la pantalla afirmando una
 * carencia que puede resultar falsa (ADR-014).
 *
 * El botón «Ocultar» es la salida explícita. Al desmontar la sección el foco se
 * quedaría huérfano, así que se avisa al contenedor con `onDescartar` para que
 * lo recoja — el foco no puede caerse al `body` sin más.
 *
 * **Dónde va.** Debajo de «Tu día», para no desplazar la tesis de la pantalla…
 * salvo en una cuenta recién creada. Ahí lo primero que se veía era «sin
 * cambios», cuatro ceros y una agenda vacía, y lo único accionable quedaba
 * debajo. Así que con los tres pasos **confirmados** pendientes la banda sube
 * arriba del todo, y en cuanto hay uno hecho vuelve a su sitio
 * (`posicionDe`). Con alguno sin comprobar se queda abajo: subirla sería
 * afirmar una cuenta vacía que puede no serlo, la misma regla que la tiene
 * oculta mientras carga.
 *
 * **Un solo aviso de inicio** (2026-12-30). Arriba lleva dentro lo que antes
 * eran dos avisos más: qué es el ámbito y que no consta a qué se dedica la
 * empresa (`usePasoPideElPerfil`). A 1440 px no pasa de unos 215 px de alto,
 * para que los concursos empiecen en la primera pantalla.
 */

export type PosicionPrimerosPasos = "arriba" | "abajo";

/** Arriba solo con cero pasos hechos y ninguno por comprobar. */
export function posicionDe(progreso: Progreso): PosicionPrimerosPasos {
  return progreso.hechos === 0 && progreso.sinResolver === 0 ? "arriba" : "abajo";
}

/** Los pasos que se pueden enseñar y sus señales, o `null` si la banda no va. */
function usePasosVisibles() {
  const { descartado, pasos, senales } = usePasos();
  return descartado || !debeMostrarse(pasos) ? null : { pasos, senales };
}

function usePasos() {
  // El descarte se lee como store externo, no en un efecto: así el primer
  // render del cliente ya sabe si la banda está oculta y las tres queries no
  // llegan a lanzarse en quien no las necesita. En servidor no hay preferencia
  // que leer, pero da igual: allí las señales están todas «cargando» y la banda
  // no se pinta de todos modos, así que no hay desajuste de hidratación.
  const descartado = useSyncExternalStore(suscribirDescarte, estaDescartado, estaDescartadoEnServidor);
  const senales = useSenalesOnboarding(!descartado);
  const esPersonal = useOrganizacionPersonal();
  return { descartado, pasos: derivarPasos(senales, esPersonal), senales, esPersonal };
}

/**
 * ¿El paso de la organización ya pide lo que pide el aviso «No nos consta a qué
 * se dedica tu empresa»? Solo con la banda arriba, donde se ve antes que «Para
 * ti», y solo a quien gestiona la organización: a los demás ese paso no les deja
 * declararlo, y el aviso los lleva a su propio perfil.
 */
export function usePasoPideElPerfil(): boolean {
  const visibles = usePasosVisibles();
  const rol = useRolActivo();
  if (!visibles || (rol !== "owner" && rol !== "admin")) return false;
  return posicionDe(progresoDe(visibles.pasos)) === "arriba";
}

export function PrimerosPasos({
  onDescartar,
  posicion,
  sinPerfil = false,
}: {
  onDescartar?: () => void;
  /** No consta a qué se dedica la empresa y lo dice el paso de la organización. */
  sinPerfil?: boolean;
  /**
   * El hueco de la pantalla que ocupa esta instancia. La vista monta una en
   * cada hueco y solo se pinta la que coincide con `posicionDe`; las consultas
   * se comparten (misma clave). Sin `posicion` se pinta donde se monte.
   */
  posicion?: PosicionPrimerosPasos;
}) {
  const { descartado, pasos, senales, esPersonal } = usePasos();
  const ambitoVisto = useSyncExternalStore(suscribirAmbitoIntro, ambitoIntroVista, ambitoIntroVistaEnServidor);

  if (descartado) return null;
  // Mientras se comprueba, la franja del marco espera: si salía y luego la
  // banda iba arriba, la pantalla bajaba y volvía a subir.
  if (posicion === "arriba" && pasos.some((paso) => paso.estado === "cargando")) return <FranjaEnEspera />;
  if (!debeMostrarse(pasos)) return null;

  const progreso = progresoDe(pasos);
  const sitio = posicionDe(progreso);
  if (posicion && sitio !== posicion) return null;

  return (
    <BandaPrimerosPasos
      pasos={pasos}
      progreso={progreso}
      // Al pie no se vería al entrar: ahí la explicación sigue en la franja del marco.
      explicaAmbito={sitio === "arriba" && !ambitoVisto}
      sinPerfil={sinPerfil}
      esPersonal={esPersonal}
      sinOportunidad={senales.pursuit === false}
      onDescartar={onDescartar}
    />
  );
}
