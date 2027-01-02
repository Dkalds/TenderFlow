"use client";

import * as React from "react";
import { toast } from "@/lib/toast";
import { ApiError } from "@/lib/api-client";
import { useRolActivo } from "@/hooks/use-organization";
import { esTerminal, useMoverPursuit } from "@/hooks/use-pursuits";
import type { Pursuit, PursuitStatus, UpdatePursuitInput } from "@/hooks/use-pursuits";
import { cambioDeDecision, type Decision } from "@/components/pursuits/decidir-go-no-go";
import { statusLabel } from "@/components/pursuits/pursuit-presenters";
import { FASES, faseDe, type FaseKey } from "../_lib/fases";
import { bloqueoDeFase } from "../_lib/flujo";
import { seguirConElFoco } from "../_lib/foco";

export type Tablero = ReturnType<typeof useTablero>;

export function tituloDe(pursuit: Pursuit): string {
  return pursuit.tender_title ?? `Licitación ${pursuit.licitacion_id}`;
}

function nombreFase(key: FaseKey): string {
  return FASES.find((fase) => fase.key === key)?.titulo ?? key;
}

/**
 * El estado de arrastre del tablero y el movimiento de una tarjeta.
 *
 * Tres cosas que no son adorno:
 *
 * - **El flujo manda antes del PATCH.** El backend solo acepta avanzar a la
 *   fase siguiente o retirar (`_lib/flujo.ts`). Un movimiento que va a
 *   rechazar no se envía: se explica por qué no se puede. Por eso tampoco hay
 *   «Deshacer»: deshacer un avance es retroceder, y el flujo no tiene vuelta
 *   atrás.
 * - **`expected_version` en cada PATCH.** Un tablero es de equipo. Si alguien
 *   movió la misma tarjeta mientras ésta estaba en el aire, el backend
 *   responde 409 y aquí se deshace el movimiento optimista y se dice quién
 *   manda, en vez de pisar su cambio en silencio. Con el flujo comprobado
 *   antes, un 409 solo puede venir de ahí: de que el servidor ya tenía otro
 *   estado.
 * - **El movimiento optimista es local y efímero.** `overrides` pinta la
 *   tarjeta en su columna nueva mientras el PATCH viaja, y se borra en cuanto
 *   la invalidación trae el listado de verdad. No se toca la caché de la query:
 *   una escritura optimista sobre ella sobrevive al error y deja el tablero
 *   mintiendo hasta el siguiente refetch.
 */
export function useTablero() {
  const editable = useRolActivo() !== "viewer";
  // El aviso de error es el global de mutaciones con este `meta` (D6): un 409
  // aquí es que otra persona movió la tarjeta mientras se arrastraba.
  const mover = useMoverPursuit({
    errorDescription: (error) =>
      error instanceof ApiError && error.status === 409
        ? "Alguien del equipo la movió mientras la arrastrabas. El tablero se ha recargado con su cambio."
        : undefined,
  });
  const [overrides, setOverrides] = React.useState<Record<number, PursuitStatus | undefined>>({});
  const [arrastrandoId, setArrastrandoId] = React.useState<number | null>(null);
  const [columnaActiva, setColumnaActiva] = React.useState<FaseKey | null>(null);
  const [cierre, setCierre] = React.useState<Pursuit | null>(null);
  const [presentando, setPresentando] = React.useState<Pursuit | null>(null);
  const [decidiendoId, setDecidiendoId] = React.useState<number | null>(null);
  /** La tarjeta que lleva el anillo: la que se acaba de mover o se señaló en el río. */
  const [elegidaId, setElegidaId] = React.useState<number | null>(null);

  /** El estado que hay que pintar ahora mismo para una tarjeta. */
  const estadoDe = React.useCallback(
    (pursuit: Pursuit): PursuitStatus => overrides[pursuit.id] ?? pursuit.status,
    [overrides],
  );

  // Sin `useCallback`: `mover` es otro en cada render, así que no memorizaría nada.
  /** La pinta en esa fase; sin fase, vuelve a la que diga el servidor. */
  const pintar = (id: number, status?: PursuitStatus) => setOverrides((previo) => ({ ...previo, [id]: status }));

  const aplicar = async (pursuit: Pursuit, cambios: UpdatePursuitInput & { status: PursuitStatus }) => {
    pintar(pursuit.id, cambios.status);
    setElegidaId(pursuit.id);
    try {
      await mover.mutateAsync({ id: pursuit.id, ...cambios });
      // Cerrada, su estado y no la columna: «Cerradas» no dice si se ganó.
      const hasta = esTerminal(cambios.status) ? statusLabel(cambios.status) : nombreFase(faseDe(cambios.status));
      toast.success(`«${tituloDe(pursuit)}» pasa a ${hasta}`);
    } catch {
      // El aviso es el global de mutaciones.
    } finally {
      pintar(pursuit.id);
    }
  };

  const terminarArrastre = () => {
    setArrastrandoId(null);
    setColumnaActiva(null);
  };

  const moverA = (pursuit: Pursuit, destino: FaseKey) => {
    terminarArrastre();
    // Con el movimiento aceptado y la lista sin releer, cuenta donde se ve.
    if (faseDe(estadoDe(pursuit)) === destino) return;
    const bloqueo = bloqueoDeFase(pursuit, destino);
    if (bloqueo) {
      toast.warning(`«${tituloDe(pursuit)}» no puede pasar a ${nombreFase(destino)}`, {
        description: bloqueo,
      });
      return;
    }
    // Cerrar no es mover: hay tres resultados detrás de esa columna y el
    // motivo alimenta el informe de pérdidas, así que se pregunta.
    if (destino === "cerrada") {
      setCierre(pursuit);
      return;
    }
    // Presentar tampoco tiene vuelta atrás: la tarjeta se queda en su columna
    // hasta que el diálogo lo confirma.
    if (destino === "submitted") {
      setPresentando(pursuit);
      return;
    }
    void aplicar(pursuit, { status: destino, expected_version: pursuit.version });
    // Arrastrada, el foco no estaba en ella, y seguirla movería la página.
    if (arrastrandoId == null) seguirConElFoco(pursuit.id);
  };

  /**
   * El Go y el No-Go no se pintan por adelantado: la tarjeta saltaría de columna
   * con la capa abierta y, si el servidor lo rechaza, se perdería el motivo
   * escrito.
   */
  const decidir = async (pursuit: Pursuit, tomada: Decision, alGuardar: () => void) => {
    setDecidiendoId(pursuit.id);
    try {
      await mover.mutateAsync({ id: pursuit.id, ...cambioDeDecision(tomada, pursuit.version) });
      alGuardar();
      setElegidaId(pursuit.id);
      seguirConElFoco(pursuit.id);
      toast.success(
        `«${tituloDe(pursuit)}» ${tomada.decision === "go" ? `pasa a ${nombreFase("preparing")}` : "queda retirada"}`,
      );
    } catch {
      // El aviso es el global de mutaciones; la capa sigue abierta con lo escrito.
    } finally {
      setDecidiendoId(null);
    }
  };

  const confirmarCierre = (cambios: UpdatePursuitInput & { status: PursuitStatus }) => {
    setCierre(null);
    if (cierre) void aplicar(cierre, cambios);
  };

  return {
    editable,
    estadoDe,
    arrastrandoId,
    columnaActiva,
    cierre,
    empezarArrastre: (pursuit: Pursuit) => setArrastrandoId(pursuit.id),
    terminarArrastre,
    sobrevolar: setColumnaActiva,
    salirDe: (key: FaseKey) => setColumnaActiva((actual) => (actual === key ? null : actual)),
    moverA,
    decidir,
    decidiendoId,
    elegidaId,
    elegir: setElegidaId,
    cancelarCierre: () => setCierre(null),
    confirmarCierre,
    presentando,
    terminarPresentada: () => setPresentando(null),
    pintarPresentada: (id: number) => pintar(id, "submitted"),
    quitarOverride: (id: number) => pintar(id),
  };
}
