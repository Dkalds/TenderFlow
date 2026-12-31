"use client";

/**
 * Seguir y dejar de seguir un órgano, siempre con «Deshacer» en el aviso.
 *
 * Seguir un órgano es crearle una cuenta en la organización activa (ver
 * `use-cuentas.ts`), y avisa a todo el equipo: por eso cualquier cambio tiene vuelta
 * atrás. Deshacer **rehace** en vez de retrasar el borrado: un borrado diferido se
 * pierde si la pestaña se cierra antes. La cuenta rehecha tiene otro id; lo que el
 * equipo ve —nombre, órganos, nota, etiquetas— es lo mismo.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";

import type { Cuenta, CuentaOrgano } from "@/hooks/use-cuentas";
import { useActiveOrganizationId, type OrganizacionActiva } from "@/hooks/use-organization";
import { registrarEvento } from "@/lib/analytics";
import { apiGet, apiMutate } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { notifyMutationError } from "@/lib/query-feedback";
import { cuentaKeys, etiquetaKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { conOrganizacion } from "@/lib/utils";

/** Un cambio en lo que se sigue. Los dos últimos son la vuelta atrás de «dejar». */
type Cambio =
  | { tipo: "seguir"; organo: string; organoNorm: string }
  /** Con `organoNorm`, solo ese órgano, y el cliente si no tiene otro. Sin él, el cliente entero. */
  | { tipo: "dejar"; cuenta: Cuenta; organoNorm: string | null }
  | { tipo: "devolver"; cuenta: Cuenta; organo: CuentaOrgano }
  | { tipo: "rehacer"; cuenta: Cuenta; etiquetaIds: number[] };

/** Un cambio lleva su organización: al deshacerlo, la pantalla puede estar ya en otra. */
interface Pedido {
  cambio: Cambio;
  organizationId: OrganizacionActiva;
  aviso?: string;
}

/** Lo que enseñan los botones desde el clic, antes de que conteste el servidor. */
function aplicar(cuentas: Cuenta[], cambio: Cambio): Cuenta[] {
  switch (cambio.tipo) {
    case "seguir": {
      const { organo, organoNorm } = cambio;
      const id = -Date.now(); // Negativo: no colisiona con ninguno real.
      const suyo = { organo_nombre: organo, organo_norm: organoNorm };
      const provisional = { id, organization_id: 0, nombre: organo, created_at: new Date().toISOString() };
      return [...cuentas, { ...provisional, ...suyo, organos: [{ id, ...suyo }] }];
    }
    case "rehacer":
      return [...cuentas, { ...cambio.cuenta, id: -Date.now() }];
    case "dejar":
      return cuentas.flatMap((cuenta) => {
        // Por su órgano también: la recién seguida puede tener aún el id provisional.
        if (cuenta.id !== cambio.cuenta.id && cuenta.organo_norm !== cambio.cuenta.organo_norm) return cuenta;
        const otros = (cuenta.organos ?? []).filter(({ organo_norm }) => organo_norm !== cambio.organoNorm);
        return cambio.organoNorm === null || otros.length === 0 ? [] : { ...cuenta, organos: otros };
      });
    case "devolver":
      return cuentas.map((cuenta) =>
        cuenta.id === cambio.cuenta.id ? { ...cuenta, organos: [...(cuenta.organos ?? []), cambio.organo] } : cuenta,
      );
  }
}

const tiene = (cuenta: Cuenta, organoNorm: string) =>
  (cuenta.organos ?? []).some(({ organo_norm }) => organo_norm === organoNorm);

/** Ese cliente entre los de ahora: el mismo, o el que alguien rehízo con «Deshacer», que tiene otro id. */
const elDeAhora = (cuentas: Cuenta[], { id, nombre, organos }: Cuenta) =>
  cuentas.find((cuenta) => cuenta.id === id) ??
  cuentas.find((cuenta) => cuenta.nombre === nombre && organos?.some(({ organo_norm }) => tiene(cuenta, organo_norm)));

/** Lo que alguien ha vuelto a seguir de un cliente borrado, si no lo ha juntado con órganos de otro. */
const parteDe = (cuentas: Cuenta[], borrado: Cuenta) =>
  cuentas.find(({ organos }) => organos?.length && organos.every(({ organo_norm }) => tiene(borrado, organo_norm)));

/** Los que admite la API en un alta (`MAX_ORGANOS_POR_ALTA`); un cliente puede llegar a tener más. */
const ORGANOS_POR_PETICION = 50;

/** Hace el cambio en el servidor y devuelve el que lo desharía, si hay algo que deshacer. */
async function ejecutar({ cambio, organizationId }: Pedido): Promise<Cambio | null> {
  const pedir = <T>(metodo: "POST" | "PATCH" | "DELETE", ruta: string, cuerpo?: object) =>
    apiMutate<T>(metodo, conOrganizacion(`/api/v1${ruta}`, organizationId), cuerpo);
  // La lista de la pantalla puede ser de hace un rato: aquí cuenta lo que el equipo tiene ahora.
  const deAhora = () =>
    apiGet("/api/v1/cuentas", { params: { query: { organization_id: organizationId ?? undefined } } });

  switch (cambio.tipo) {
    case "seguir": {
      const { organo, organoNorm } = cambio;
      const yaEstaba = (await deAhora()).some((cuenta) => tiene(cuenta, organoNorm));
      const cuenta = await pedir<Cuenta>("POST", "/cuentas", { organo });
      // Si ya lo seguía otra persona, deshacer borraría lo suyo.
      return yaEstaba ? null : { tipo: "dejar", cuenta, organoNorm };
    }
    case "dejar": {
      const { organoNorm } = cambio;
      const cuentas = await deAhora();
      // Un órgano es de un solo cliente: buscarlo por él vale aunque el cliente haya cambiado.
      const cuenta =
        organoNorm === null ? elDeAhora(cuentas, cambio.cuenta) : cuentas.find((suya) => tiene(suya, organoNorm));
      if (!cuenta) return null; // Otra persona lo ha quitado ya.
      const organo = cuenta.organos?.find(({ organo_norm }) => organo_norm === organoNorm);
      if (organo && (cuenta.organos ?? []).length > 1) {
        await pedir("DELETE", `/cuentas/${cuenta.id}/organos/${organo.id}`);
        return { tipo: "devolver", cuenta, organo };
      }
      // Antes de borrar: con la cuenta se van sus etiquetas, y sin ellas no se podría rehacer.
      const id = String(cuenta.id);
      const { por_objeto } = await pedir<Schemas["EtiquetasPorObjeto"]>("POST", "/etiquetas/por-objeto", {
        objeto_tipo: "cuenta",
        objeto_ids: [id],
      });
      await pedir("DELETE", `/cuentas/${id}`).catch(async (error: unknown) => {
        // Si se borró y lo que se perdió fue la respuesta, hay que poder deshacerlo igual. También
        // si no se puede saber: rehacer lo que sigue ahí no hace nada, y sin ello se perdería.
        const quedan = await deAhora().catch(() => []);
        if (quedan.some((suya) => suya.id === cuenta.id)) throw error;
      });
      return { tipo: "rehacer", cuenta, etiquetaIds: (por_objeto?.[id] ?? []).map((etiqueta) => etiqueta.id) };
    }
    case "devolver": {
      const { id } = elDeAhora(await deAhora(), cambio.cuenta) ?? cambio.cuenta;
      await pedir("POST", `/cuentas/${id}/organos`, { organos: [cambio.organo.organo_nombre] });
      return null;
    }
    case "rehacer": {
      const { nombre, nota, organos = [] } = cambio.cuenta;
      const cuentas = await deAhora();
      // Puede estar ya, entero o a medias: al reintentar, si lo que falló fue una etiqueta o se
      // perdió la respuesta, o porque alguien ha vuelto a seguir uno de sus órganos.
      const yaEsta = elDeAhora(cuentas, cambio.cuenta) ?? parteDe(cuentas, cambio.cuenta);
      const faltan = organos
        .filter(({ organo_norm }) => !yaEsta || !tiene(yaEsta, organo_norm))
        .map(({ organo_nombre }) => organo_nombre);
      const tanda = () => faltan.splice(0, ORGANOS_POR_PETICION);
      const rehecha =
        yaEsta ?? (await pedir<Cuenta>("POST", "/cuentas", { nombre, organos: tanda(), ...(nota ? { nota } : {}) }));
      while (faltan.length > 0) await pedir("POST", `/cuentas/${rehecha.id}/organos`, { organos: tanda() });
      // Con el nombre de un órgano nació del botón «Seguir»; cualquier otro se lo ha puesto alguien.
      const sinNombrar = rehecha.organos?.some(({ organo_nombre }) => organo_nombre === rehecha.nombre);
      // shortcut: si ya tiene otra nota, la borrada no vuelve; juntarlas si alguien la echa en falta.
      const cambios = {
        ...(sinNombrar && rehecha.nombre !== nombre ? { nombre } : {}),
        ...(nota && !rehecha.nota ? { nota } : {}),
      };
      if (Object.keys(cambios).length > 0) await pedir("PATCH", `/cuentas/${rehecha.id}`, cambios);
      for (const etiquetaId of cambio.etiquetaIds) {
        await pedir("POST", "/etiquetas/aplicar", {
          etiqueta_id: etiquetaId,
          objeto_tipo: "cuenta",
          objeto_id: String(rehecha.id),
        });
      }
      return null;
    }
  }
}

const CLAVE = ["seguir-organo"];

export function useSeguirOrgano() {
  const qc = useQueryClient();
  const organizationId = useActiveOrganizationId();

  const mutacion = useMutation({
    mutationKey: CLAVE,
    mutationFn: ejecutar,
    onMutate: async (pedido: Pedido) => {
      const clave = cuentaKeys.lista(pedido.organizationId);
      await qc.cancelQueries({ queryKey: clave });
      const previas = qc.getQueryData<Cuenta[]>(clave);
      qc.setQueryData<Cuenta[]>(clave, (cuentas) => cuentas && aplicar(cuentas, pedido.cambio));
      return { previas };
    },
    // Avisa `onError`, que sabe cómo reintentarlo.
    meta: { silent: true },
    onError: (error, pedido, contexto) => {
      if (contexto?.previas) qc.setQueryData(cuentaKeys.lista(pedido.organizationId), contexto.previas);
      // Al deshacer, lo borrado ya solo existe en este cambio: sin reintentarlo se pierde.
      const esVuelta = pedido.cambio.tipo === "rehacer" || pedido.cambio.tipo === "devolver";
      notifyMutationError(error, {
        errorTitle: "No se pudo guardar el cambio",
        accion: esVuelta ? { label: "Reintentar", onClick: () => mutacion.mutate(pedido) } : undefined,
      });
    },
    // En las opciones del hook y no en las de `mutate`: al dejar de seguir, la fila que
    // tiene el botón puede haberse ido ya, y las de `mutate` no se llamarían.
    onSuccess: (vuelta, { cambio, aviso, organizationId: suya }) => {
      // El órgano no viaja: revelaría a quién persigue la organización.
      registrarEvento("organo_seguido", { accion: cambio.tipo === "dejar" ? "dejar_de_seguir" : "seguir" });
      if (!aviso) return;
      const deshacer = vuelta && (() => mutacion.mutate({ cambio: vuelta, organizationId: suya }));
      // Quitar el último órgano de un cliente se lo lleva entero: se dice el cliente.
      const mensaje = vuelta?.tipo === "rehacer" ? `Ya no sigues a ${vuelta.cuenta.nombre}.` : aviso;
      toast(mensaje, deshacer ? { action: { label: "Deshacer", onClick: deshacer } } : undefined);
    },
    // Sin esperar a que se relea: el botón queda listo, y «Deshacer» puede llegar antes.
    onSettled: () => {
      // Con otro cambio en vuelo, releer ahora lo pintaría como no hecho; ya releerá él.
      if (qc.isMutating({ mutationKey: CLAVE }) > 1) return;
      void qc.invalidateQueries({ queryKey: etiquetaKeys.all });
      void qc.invalidateQueries({ queryKey: cuentaKeys.all });
    },
  });
  const cambiar = (cambio: Cambio, aviso: string) => mutacion.mutate({ cambio, aviso, organizationId });

  return {
    seguir: (organo: string, organoNorm: string) =>
      cambiar({ tipo: "seguir", organo, organoNorm }, `Sigues a ${organo}.`),
    /** Deja ese órgano, y si era el único de su cliente, al cliente. */
    dejarOrgano: (cuenta: Cuenta, organo: string, organoNorm: string) =>
      cambiar({ tipo: "dejar", cuenta, organoNorm }, `Ya no sigues a ${organo}.`),
    /** Deja al cliente entero, con todos sus órganos. */
    dejarCliente: (cuenta: Cuenta) =>
      cambiar({ tipo: "dejar", cuenta, organoNorm: null }, `Ya no sigues a ${cuenta.nombre}.`),
    enVuelo: mutacion.isPending,
  };
}
