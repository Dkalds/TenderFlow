"use client";

/**
 * Cola de solicitudes de acceso: las dos consultas, la de concesiones y las dos
 * mutaciones que las mueven.
 *
 * **La vista por defecto son las pendientes, y no es cosmética.** El endpoint
 * devuelve las N más recientes ordenadas por `created_at DESC` mezclando los
 * tres estados, así que pedirlo sin filtro hacía que, en cuanto la cola
 * histórica superase la ventana, una solicitud pendiente antigua se cayera por
 * abajo sin forma de volver a ella. En un producto de acceso por invitación eso
 * no es una fila perdida en una tabla: es una persona que escribió pidiendo
 * entrar y a la que nunca nadie contestó. Por el mismo motivo el contador de la
 * cabecera sale de su propia consulta filtrada por estado y no de contar
 * pendientes dentro de la ventana que se esté mirando — un contador calculado
 * sobre una lista truncada da siempre la respuesta tranquilizadora.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";

export interface SolicitudAcceso {
  id: number;
  email: string;
  empresa?: string | null;
  mensaje?: string | null;
  origen?: string | null;
  estado: string;
  created_at?: string | null;
}

/**
 * Respuesta del PATCH. `notificado` es `null` cuando no se pidió aviso, y
 * `false` cuando se pidió y no salió: son casos distintos y se cuentan distinto.
 */
interface CambioEstado {
  status: string;
  notificado: boolean | null;
  grant_id?: number | null;
}

export interface AccessGrant {
  id: number;
  kind: "email" | "domain";
  value: string;
  active: boolean;
  /** `users.id` de quien concedió; `null` si no se registró o la cuenta ya no existe. */
  granted_by?: number | null;
  /** Nombre (o correo) de quien concedió, resuelto por la API. */
  granted_by_name?: string | null;
  /** `auto:<regla>` si la concedió una regla y no una persona. */
  granted_by_rule?: string | null;
  /** Primera vez que se concedió. */
  created_at?: string | null;
  /** Última vez que cambió: la concesión vigente, o la revocación si está revocada. */
  updated_at?: string | null;
  revoked_at?: string | null;
}

/**
 * La solicitud sobre la que se vuelve a conceder una concesión revocada.
 *
 * La API no tiene una ruta para conceder sin solicitud: el único camino que
 * reactiva la fila es el `PATCH … conceder` sobre una solicitud cuyo correo dé
 * ese valor (el correo mismo, o su dominio). Se toma la más reciente —la lista
 * viene por `created_at DESC`—. Sin solicitud que case no hay forma de volver a
 * conceder desde aquí y el panel lo dice.
 */
export function solicitudParaConcesion(
  grant: AccessGrant,
  solicitudes: SolicitudAcceso[] | undefined,
): SolicitudAcceso | undefined {
  const valor = grant.value.trim().toLowerCase();
  return solicitudes?.find((solicitud) => {
    const correo = solicitud.email.trim().toLowerCase();
    return grant.kind === "email" ? correo === valor : correo.endsWith(`@${valor}`);
  });
}

/**
 * Tope que acepta el endpoint (`limit: int = Query(100, ge=1, le=500)`).
 *
 * Se pide el máximo en vez del defecto de 100: la cola de pendientes de un
 * producto por invitación no llega a 500 en la práctica, así que en la vista
 * que importa no hay truncado real. Cuando lo haya, se dice — ver `truncada`.
 */
const LIMITE = 500;

export interface OpcionesSolicitudesAcceso {
  /**
   * Filas por respuesta. Por defecto `LIMITE`, y nunca por encima: el endpoint
   * responde 422 a más de 500.
   *
   * La app no lo pasa. Existe para que un test pueda llegar al tope con tres
   * filas: con el de verdad tiene que pintar 500 filas completas en jsdom, y
   * con la suite entera en paralelo ese render pasaba de los 5 s del timeout.
   */
  limite?: number;
}

/** Qué mitad de la cola se está mirando. */
export type Vista = "pendiente" | "historico";

export interface CambioEstadoVars {
  id: number;
  estado: string;
  notificar?: boolean;
  conceder?: "email" | "domain";
}

async function cargarSolicitudes(query: string): Promise<SolicitudAcceso[]> {
  return fetchWithAuth<SolicitudAcceso[]>(`/api/v1/admin/solicitudes-acceso?${query}`);
}

/**
 * Cuántas solicitudes esperan a una persona, para el contador de la pestaña.
 *
 * Es la misma consulta que la lista de pendientes de la tarjeta —misma clave,
 * misma `queryFn`—, así que entrar en Administración no la vuelve a pedir y el
 * número de la pestaña no puede discrepar del de la tarjeta. `truncado` avisa
 * de que hay al menos esas: el endpoint no da más de `LIMITE` filas.
 */
export function usePendientesDeAcceso({ enabled = true }: { enabled?: boolean } = {}) {
  const { data } = useQuery<SolicitudAcceso[]>({
    queryKey: [...adminKeys.solicitudes.vista("pendiente"), LIMITE],
    queryFn: () => cargarSolicitudes(`estado=pendiente&limit=${LIMITE}`),
    enabled,
    // Un contador que no llega no es un incidente: la pestaña va sin número.
    meta: META_ERROR_EN_LINEA,
  });
  return { total: data?.length, truncado: data?.length === LIMITE };
}

export function useSolicitudesAcceso({ limite = LIMITE }: OpcionesSolicitudesAcceso = {}) {
  const queryClient = useQueryClient();
  const [vista, setVista] = useState<Vista>("pendiente");

  // Dos consultas y no una lista filtrada en cliente. Filtrar aquí es
  // exactamente lo que fallaba: el recorte del servidor ya se había llevado por
  // delante las pendientes viejas antes de que llegaran a este componente.
  //
  // El tope va en la clave porque cambia la respuesta: con otro tope no se
  // puede reutilizar la misma caché. Va detrás de la clave de la fábrica, así
  // que invalidar `adminKeys.solicitudes.all` sigue alcanzando a las dos.
  const pendientesQuery = useQuery<SolicitudAcceso[]>({
    queryKey: [...adminKeys.solicitudes.vista("pendiente"), limite],
    queryFn: () => cargarSolicitudes(`estado=pendiente&limit=${limite}`),
    // Las dos listas pintan su fallo en el panel (`PanelError`): sin toast.
    meta: META_ERROR_EN_LINEA,
  });

  // El histórico sólo se pide si alguien lo abre: es la vista de consulta, no
  // la de trabajo, y no tiene por qué costar una petición a cada apertura del
  // panel.
  const grantsQuery = useQuery<AccessGrant[]>({
    queryKey: adminKeys.accessGrants,
    // Con las revocadas: el panel las enseña y deja volver a concederlas.
    queryFn: () =>
      fetchWithAuth<AccessGrant[]>("/api/v1/admin/solicitudes-acceso/grants?include_inactive=true"),
    // También se pinta en el panel: un fallo aquí no es «no hay concesiones».
    meta: META_ERROR_EN_LINEA,
  });

  // Volver a conceder una revocada necesita su solicitud (ver
  // `solicitudParaConcesion`), que puede estar en cualquier estado: por eso el
  // histórico también se pide cuando hay revocadas que mostrar, con la misma
  // clave que la vista «Todas» y sin duplicar la petición.
  const hayRevocadas = grantsQuery.data?.some((grant) => !grant.active) ?? false;
  const historicoQuery = useQuery<SolicitudAcceso[]>({
    queryKey: [...adminKeys.solicitudes.vista("historico"), limite],
    queryFn: () => cargarSolicitudes(`limit=${limite}`),
    enabled: vista === "historico" || hayRevocadas,
    meta: META_ERROR_EN_LINEA,
  });

  const activa = vista === "pendiente" ? pendientesQuery : historicoQuery;

  const cambiarEstado = useMutation({
    mutationFn: (vars: CambioEstadoVars) =>
      apiMutate<CambioEstado>("PATCH", `/api/v1/admin/solicitudes-acceso/${vars.id}`, {
        estado: vars.estado,
        notificar: vars.notificar ?? false,
        conceder: vars.conceder ?? null,
      }),
    onSuccess: (respuesta) => {
      void queryClient.invalidateQueries({ queryKey: adminKeys.solicitudes.all });
      void queryClient.invalidateQueries({ queryKey: adminKeys.accessGrants });
      void queryClient.invalidateQueries({ queryKey: adminKeys.auditoria });
      // `notificado` distingue tres cosas y las tres importan: no se pidió
      // aviso (`null`), salió (`true`), o se pidió y NO salió (`false`). Sin
      // este reparto, un SMTP mal configurado dejaba al operador convencido de
      // que había avisado a alguien a quien nadie escribió — que es justo el
      // fallo silencioso que el campo existe para delatar.
      if (respuesta?.notificado === true) {
        toast.success("Solicitud atendida y aviso enviado");
      } else if (respuesta?.notificado === false) {
        toast.warning("Solicitud atendida, pero el aviso no salió", {
          description: "Revisa la configuración de correo o escríbele a mano.",
        });
      } else {
        toast.success("Solicitud actualizada");
      }
    },
    // Un solo aviso de error: el global (`providers.tsx`) lo pinta con este
    // título y el `detail` de la API —p. ej. el motivo de un dominio no
    // concedible, un 422—. Un `onError` con su propio toast lo duplicaba.
    meta: { errorTitle: "No se pudo actualizar la solicitud" },
  });

  const revocar = useMutation({
    mutationFn: (grantId: number) =>
      apiMutate("DELETE", `/api/v1/admin/solicitudes-acceso/grants/${grantId}`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: adminKeys.accessGrants });
      void queryClient.invalidateQueries({ queryKey: adminKeys.auditoria });
      toast.success("Acceso revocado para nuevos inicios de sesión");
    },
    meta: { errorTitle: "No se pudo revocar el acceso" },
  });

  const solicitudes = activa.data ?? [];
  // `undefined` mientras la consulta de pendientes no ha respondido: sin dato
  // no se pinta el contador, en vez de afirmar un cero que aún no se sabe.
  const pendientes = pendientesQuery.data?.length;

  return {
    vista,
    setVista,
    solicitudes,
    isLoading: activa.isLoading,
    error: activa.error,
    reintentar: () => void activa.refetch(),
    pendientes,
    limite,
    // Una lista que llega justo al tope no es "N": es "al menos N". Decirlo con
    // un `+` es la diferencia entre un número y una promesa que no se sostiene.
    truncada: solicitudes.length >= limite,
    pendientesTruncado: pendientes !== undefined && pendientes >= limite,
    grants: grantsQuery.data,
    grantsLoading: grantsQuery.isLoading,
    grantsError: grantsQuery.error,
    reintentarGrants: () => void grantsQuery.refetch(),
    /** Todas las solicitudes, para casar una concesión revocada con la suya. */
    historico: historicoQuery.data,
    cambiarEstado,
    revocar,
  };
}
