"use client";

/**
 * Quién puede entrar: la cola de solicitudes, las concesiones, los invitados a
 * un equipo que se quedan en la puerta y las mutaciones que los mueven.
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
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import { apiGet, apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";
import { META_SESION_RECIENTE } from "@/lib/reautenticacion";

export type SolicitudAcceso = Schemas["SolicitudAccesoOut"];
export type AccessGrant = Schemas["AccessGrantOut"];
export type InvitadoSinEntrar = Schemas["InvitadoSinEntrarOut"];
/** `volver_a_conceder` solo lo manda quien devuelve a propósito un acceso que se retiró. */
export type ConcesionBody = Omit<Schemas["ConcesionBody"], "volver_a_conceder"> & { volver_a_conceder?: true };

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

/** Invitados a un equipo a los que su enlace no les sirve, y las invitaciones que caducaron. */
export function useInvitadosSinAcceso({ enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: adminKeys.invitadosSinAcceso,
    queryFn: () => apiGet("/api/v1/admin/solicitudes-acceso/invitados"),
    enabled,
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * Cuánta gente espera a que se le dé acceso, para el contador de la pestaña:
 * las solicitudes pendientes y los invitados que no pueden entrar. Una
 * invitación caducada no cuenta: la arregla su equipo, no dar el acceso.
 *
 * Son las mismas consultas que las listas de la tarjeta —misma clave, misma
 * `queryFn`—, así que entrar en Administración no las vuelve a pedir. Cuenta
 * personas y no filas: quien está en las dos listas espera una sola decisión.
 * `truncado` avisa de que hay al menos esas: el endpoint no da más de `LIMITE` filas.
 */
export function usePendientesDeAcceso({ enabled = true }: { enabled?: boolean } = {}) {
  const { data, isLoading, refetch } = useQuery<SolicitudAcceso[]>({
    queryKey: [...adminKeys.solicitudes.vista("pendiente"), LIMITE],
    queryFn: () => cargarSolicitudes(`estado=pendiente&limit=${LIMITE}`),
    enabled,
    // Un contador que no llega no es un incidente: la pestaña va sin número.
    meta: META_ERROR_EN_LINEA,
  });
  const invitados = useInvitadosSinAcceso({ enabled });
  const sinAcceso = invitados.data?.filter((i) => !i.tiene_acceso && !i.caducada);
  return {
    // Con una de las dos sin llegar no hay total: el de la otra pasaría por el de ambas.
    total: data && sinAcceso && new Set([...data, ...sinAcceso].map((p) => p.email.toLowerCase())).size,
    truncado: data?.length === LIMITE,
    isLoading: isLoading || invitados.isLoading,
    refetch: () => Promise.all([refetch(), invitados.refetch()]),
  };
}

const REVISAR_CORREO = "Revisa la configuración de correo o escríbele a mano.";

/** Lo que cambia al dar o quitar un acceso, la ficha de la persona incluida: dice si puede entrar. */
function refrescarAccesos(queryClient: QueryClient) {
  void queryClient.invalidateQueries({ queryKey: adminKeys.solicitudes.all });
  void queryClient.invalidateQueries({ queryKey: adminKeys.accessGrants });
  void queryClient.invalidateQueries({ queryKey: adminKeys.users });
  void queryClient.invalidateQueries({ queryKey: adminKeys.auditoria });
}

/** Da acceso a un correo o a un dominio sin que haya una solicitud. */
export function useDarAcceso() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (concesion: ConcesionBody) =>
      apiMutate<Schemas["CambioEstadoOut"]>("POST", "/api/v1/admin/solicitudes-acceso/grants", concesion),
    onSuccess: ({ notificado }) => {
      refrescarAccesos(queryClient);
      if (notificado === false) {
        toast.warning("Acceso dado; el correo no salió", { description: REVISAR_CORREO });
      } else {
        toast.success(notificado ? "Acceso dado y aviso enviado" : "Acceso dado al dominio");
      }
    },
    meta: { ...META_SESION_RECIENTE, errorTitle: "No se pudo dar el acceso" },
  });
}

/** Vuelve a mandar a una persona con acceso el correo que le dice que ya puede entrar. */
export function useReenviarAviso() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (grantId: number) =>
      apiMutate<Schemas["CambioEstadoOut"]>("POST", `/api/v1/admin/solicitudes-acceso/grants/${grantId}/aviso`),
    onSuccess: ({ notificado }) => {
      void queryClient.invalidateQueries({ queryKey: adminKeys.auditoria });
      if (notificado) toast.success("Aviso reenviado");
      else toast.warning("El correo no salió", { description: REVISAR_CORREO });
    },
    meta: { errorTitle: "No se pudo reenviar el aviso" },
  });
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

  const grantsQuery = useQuery<AccessGrant[]>({
    queryKey: adminKeys.accessGrants,
    // Con las revocadas: el panel las enseña y deja volver a concederlas.
    queryFn: () => fetchWithAuth<AccessGrant[]>("/api/v1/admin/solicitudes-acceso/grants?include_inactive=true"),
    // También se pinta en el panel: un fallo aquí no es «no hay concesiones».
    meta: META_ERROR_EN_LINEA,
  });

  // El histórico sólo se pide si alguien lo abre: es la vista de consulta, no
  // la de trabajo, y no tiene por qué costar una petición a cada apertura del
  // panel.
  const historicoQuery = useQuery<SolicitudAcceso[]>({
    queryKey: [...adminKeys.solicitudes.vista("historico"), limite],
    queryFn: () => cargarSolicitudes(`limit=${limite}`),
    enabled: vista === "historico",
    meta: META_ERROR_EN_LINEA,
  });

  const activa = vista === "pendiente" ? pendientesQuery : historicoQuery;

  const cambiarEstado = useMutation({
    mutationFn: (vars: CambioEstadoVars) =>
      apiMutate<Schemas["CambioEstadoOut"]>("PATCH", `/api/v1/admin/solicitudes-acceso/${vars.id}`, {
        estado: vars.estado,
        notificar: vars.notificar ?? false,
        conceder: vars.conceder ?? null,
      }),
    onSuccess: (respuesta) => {
      refrescarAccesos(queryClient);
      // `notificado` distingue tres cosas y las tres importan: no se pidió
      // aviso (`null`), salió (`true`), o se pidió y NO salió (`false`). Sin
      // este reparto, un SMTP mal configurado dejaba al operador convencido de
      // que había avisado a alguien a quien nadie escribió — que es justo el
      // fallo silencioso que el campo existe para delatar.
      if (respuesta?.notificado === true) {
        toast.success("Solicitud atendida y aviso enviado");
      } else if (respuesta?.notificado === false) {
        toast.warning("Solicitud atendida, pero el aviso no salió", {
          description: REVISAR_CORREO,
        });
      } else {
        toast.success("Solicitud actualizada");
      }
    },
    // Un solo aviso de error: el global (`providers.tsx`) lo pinta con este
    // título y el `detail` de la API —p. ej. el motivo de un dominio no
    // concedible, un 422—. Un `onError` con su propio toast lo duplicaba.
    meta: { ...META_SESION_RECIENTE, errorTitle: "No se pudo actualizar la solicitud" },
  });

  const revocar = useMutation({
    mutationFn: (grantId: number) => apiMutate("DELETE", `/api/v1/admin/solicitudes-acceso/grants/${grantId}`),
    onSuccess: () => {
      refrescarAccesos(queryClient);
      toast.success("Acceso revocado");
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
    cambiarEstado,
    revocar,
  };
}
