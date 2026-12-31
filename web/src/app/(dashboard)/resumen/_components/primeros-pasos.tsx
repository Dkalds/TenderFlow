"use client";

import dynamic from "next/dynamic";
import { useSyncExternalStore } from "react";
import { estaDescartado, estaDescartadoEnServidor, suscribirDescarte } from "@/components/onboarding/descarte";
import { debeMostrarse, derivarPasos, progresoDe } from "@/components/onboarding/pasos";
import { useSenalesOnboarding } from "@/hooks/use-estado-onboarding";
import { useOrganizacionPersonal } from "@/hooks/use-organization";

/** Solo lo descarga quien lo ve: una cuenta que empieza. */
export const PrimerosPasos = dynamic(() => import("./primeros-pasos-banda").then((m) => m.PrimerosPasosBanda));

/**
 * Los pasos que se pueden enseñar, y dónde. `null` si no van: con todo hecho, con
 * la banda oculta en este navegador o sin nada confirmado como pendiente, porque
 * no se afirma una carencia que puede ser falsa (ADR-014).
 *
 * Sin ningún paso hecho ocupan el sitio de las puertas, que a una cuenta vacía
 * solo le enseñarían ceros. Con alguno hecho o por comprobar van debajo de ellas.
 */
export function usePrimerosPasos() {
  // El descarte se lee como store externo, no en un efecto: quien la ocultó no
  // llega a lanzar las consultas.
  const descartado = useSyncExternalStore(suscribirDescarte, estaDescartado, estaDescartadoEnServidor);
  const pasos = derivarPasos(useSenalesOnboarding(!descartado), useOrganizacionPersonal());
  const progreso = progresoDe(pasos);
  const visibles = !descartado && debeMostrarse(pasos);
  return {
    /** Aún puede ser una cuenta vacía: las puertas esperan para no salir y quitarse. */
    comprobando: !descartado && progreso.hechos === 0 && pasos.some((paso) => paso.estado === "cargando"),
    enLugarDePuertas: visibles && progreso.hechos === 0 && progreso.sinResolver === 0,
    banda: visibles ? { pasos, progreso } : null,
  };
}
