"use client";

import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useHidratado } from "@/hooks/use-hidratado";
import { apiGet, apiMutate, fetchWithAuth } from "@/lib/api-client";
import type {
  OrganizationMemberInvite,
  OrganizationMembershipOut,
  OrganizationMembershipUpsert,
  OrganizationSummary,
  Schemas,
} from "@/lib/api-types";
import { organizationKeys } from "@/lib/claves-raiz";
import { useOrganizationStore } from "@/lib/organization-store";

// El store y `olvidarOrganizacionPorDefecto` viven en `lib/organization-store.ts`
// para que `/login` no cargue este módulo entero; se reexportan porque el resto
// de la aplicación los importa de aquí.
export { olvidarOrganizacionPorDefecto, useOrganizationStore } from "@/lib/organization-store";

/** Nombres locales estables sobre los schemas generados (ver lib/api-types.ts). */
export type Organization = OrganizationSummary;
export type OrganizationMember = OrganizationMembershipOut;
export type AddOrganizationMemberInput = OrganizationMemberInvite;
export type UpdateOrganizationMemberInput = OrganizationMembershipUpsert;
export type OrganizationRole = OrganizationSummary["role"];
export type OrganizationMembershipStatus = OrganizationMembershipOut["status"];

/** El estado con el que pinta el servidor, que no espera este listado. */
const LISTADO_PENDIENTE = { data: undefined, isPending: true, isLoading: true, isError: false };

/**
 * El listado lo pide el marco, que se hidrata antes que la página: mientras una
 * pantalla hidrata su HTML recibe lo mismo que vio el servidor (`useHidratado`).
 */
export function useOrganizations() {
  const hidratado = useHidratado();
  const { data, isPending, isLoading, isError } = useQuery({
    queryKey: organizationKeys.all,
    queryFn: ({ signal }) => apiGet("/api/v1/organizations", { signal }),
    select: (organizations) => (Array.isArray(organizations) ? organizations : []),
    staleTime: 5 * 60_000,
  });
  return hidratado ? { data, isPending, isLoading, isError } : LISTADO_PENDIENTE;
}

/**
 * Organización que se usa mientras la persona no haya elegido ninguna: la
 * primera de equipo y, si no pertenece a ninguno, la personal.
 *
 * `GET /organizations` devuelve la personal primero (`ORDER BY is_personal
 * DESC`), así que quedarse con la primera dejaba a cualquier miembro de un
 * equipo mirando una organización vacía —la Agenda, Dirección y el resto de
 * pantallas con ámbito— hasta que encontraba el selector del menú de cuenta.
 * El trabajo compartido vive en el equipo; la personal es el caso de quien
 * todavía no tiene uno.
 */
export function organizacionPorDefecto(organizations: readonly Organization[]): number | null {
  const equipo = organizations.find((organization) => !organization.is_personal);
  return (equipo ?? organizations[0])?.id ?? null;
}

/**
 * Organización con la que una pantalla pregunta a la API. **Tres** estados, no
 * dos:
 *
 * - `undefined` — todavía no se sabe. `GET /organizations` sigue en vuelo y no
 *   hay nada que adelantar: ni elección guardada ni una por defecto ya
 *   confirmada en este navegador.
 * - `null` — ya se sabe, y no hay ninguna que mandar. Omitir `organization_id`
 *   es entonces la respuesta correcta: el backend resuelve la personal.
 * - `number` — ya se sabe cuál.
 *
 * Los dos primeros estaban colapsados en un único `null`, y la diferencia
 * importa: con un solo valor, toda consulta con ámbito salía en el primer
 * render preguntando por la personal y se corregía al siguiente. En un listado
 * eso es un parpadeo con los datos de otra organización; en una ficha
 * —`GET /pursuits/{id}`— es un 404 «Oportunidad no encontrada» con su toast
 * rojo, porque el expediente del equipo no está en la personal.
 */
export type OrganizacionActiva = number | null | undefined;

export function useActiveOrganizationId(): OrganizacionActiva {
  const selected = useOrganizationStore((state) => state.activeOrganizationId);
  const recordada = useOrganizationStore((state) => state.ultimaPorDefecto);
  const organizations = useOrganizations();
  const porDefecto = organizations.data ? organizacionPorDefecto(organizations.data) : undefined;

  // Con el listado delante se apunta cuál es la de por defecto, para que la
  // próxima carga completa no tenga que esperarlo. En un efecto y no mientras
  // se pinta: escribir en el store durante el render actualizaría a la vez a
  // los demás componentes suscritos. Lo intentan todos los consumidores; sólo
  // el primero escribe.
  useEffect(() => {
    if (porDefecto === undefined) return;
    const store = useOrganizationStore.getState();
    if (store.ultimaPorDefecto !== porDefecto) store.recordarPorDefecto(porDefecto);
  }, [porDefecto]);

  // Una elección guardada se adelanta al listado: quien ya eligió no espera. Si
  // resulta que ya no pertenece a esa organización, los casos de abajo la
  // corrigen en cuanto llega la respuesta.
  if (selected && !organizations.data) {
    return selected;
  }
  if (selected && organizations.data?.some((organization) => organization.id === selected)) {
    return selected;
  }
  if (porDefecto !== undefined) {
    return porDefecto;
  }
  // Sin elección guardada se adelanta la última por defecto que confirmó el
  // listado. Esperarlo costaba un viaje de ida y vuelta entero antes de lanzar
  // el Radar, la Agenda, las oportunidades y las métricas en cada carga
  // completa, para acabar casi siempre en la misma organización. Si ha dejado
  // de serlo, `porDefecto` la corrige en cuanto contesta `/organizations`: las
  // consultas cambian de clave y se repiten con la buena. Se lee del store y
  // no de `localStorage` a mano: durante la hidratación zustand entrega el
  // estado inicial, así que el primer render del cliente coincide con el HTML
  // del servidor, que no ve esta caché.
  if (recordada !== undefined) {
    return recordada;
  }
  // Sin nada que adelantar, hasta que `/organizations` conteste no se sabe
  // contra cuál se pregunta. Un fallo no cuenta como pendiente —la query sale
  // de `pending` al agotar reintentos— y cae en el valor por defecto de una
  // lista vacía (`null`), que es el comportamiento de siempre.
  if (organizations.isPending) {
    return undefined;
  }
  return organizacionPorDefecto([]);
}

/**
 * ¿Ya se sabe contra qué organización preguntar?
 *
 * Es el `enabled` de toda consulta con ámbito. `null` —no hay ninguna, la
 * resuelve el backend— **sí** es una respuesta y deja pasar la consulta; sólo
 * `undefined` la retiene.
 */
export function organizacionResuelta(organizationId: OrganizacionActiva): boolean {
  return organizationId !== undefined;
}

/**
 * Rol de la persona en la organización activa; `undefined` mientras no se sabe.
 *
 * Sirve para **esconder** lo que el rol no puede hacer, no para impedirlo: el
 * permiso lo decide la API, y un `viewer` que escribe recibe 403 igual. Sin
 * esto la pantalla le ofrece botones que siempre fallan.
 *
 * Sin organización (`null`) el backend resuelve la personal, que es de quien
 * pregunta: ahí se es `owner`.
 */
export function useRolActivo(): OrganizationRole | undefined {
  const organizationId = useActiveOrganizationId();
  const organizations = useOrganizations();
  if (organizationId === undefined) return undefined;
  if (organizationId === null) return "owner";
  return organizations.data?.find((organization) => organization.id === organizationId)?.role;
}

/**
 * ¿Puede escribir en la organización activa? `false` mientras no se sabe: un
 * botón que aparece al cargar es menos grave que uno que un `viewer` alcanza a
 * pulsar antes de que desaparezca.
 */
export function usePuedeEscribir(): boolean {
  const rol = useRolActivo();
  return rol !== undefined && rol !== "viewer";
}

/** ¿La organización activa es la personal? Esa no concurre: ni NIF ni capacidad. */
export function useOrganizacionPersonal(): boolean {
  const organizationId = useActiveOrganizationId();
  const { data } = useOrganizations();
  return data?.find(({ id }) => id === organizationId)?.is_personal ?? false;
}

/**
 * Miembros de una organización.
 *
 * Tiene siete consumidores y solo dos pintan el fallo en línea (`MiembrosCard`
 * y `CicloOrganizacion`, en pestañas distintas de /equipo, que Radix monta de
 * una en una). Los demás son selectores y nombres —responsable de una
 * oportunidad, filtro del tablero, autores de la auditoría— para los que el
 * toast global es el único aviso: silenciar la consulta entera los dejaría
 * mudos. Por eso el silencio lo pide quien pinta el error, con
 * `{ errorEnLinea: true }` (D6). El `meta` es el de `META_ERROR_EN_LINEA`
 * escrito aquí: importar `lib/query-feedback` traería `sonner` y el cliente de
 * API a todo el que importa este módulo.
 */
export function useOrganizationMembers(
  organizationId: OrganizacionActiva,
  { errorEnLinea = false }: { errorEnLinea?: boolean } = {},
) {
  return useQuery({
    queryKey: organizationKeys.members(organizationId),
    queryFn: ({ signal }) =>
      fetchWithAuth<OrganizationMember[]>(`/api/v1/organizations/${organizationId}/members`, { signal }),
    select: (members) => (Array.isArray(members) ? members : []),
    enabled: organizationId != null,
    staleTime: 30_000,
    meta: errorEnLinea ? { silent: true } : undefined,
  });
}

export function useCreateOrganization() {
  const queryClient = useQueryClient();
  const setActiveOrganizationId = useOrganizationStore((state) => state.setActiveOrganizationId);
  return useMutation({
    meta: { errorTitle: "No se pudo crear la organización" },
    mutationFn: (name: string) => apiMutate<Organization>("POST", "/api/v1/organizations", { name }),
    onSuccess: async (organization) => {
      await queryClient.invalidateQueries({ queryKey: organizationKeys.all });
      setActiveOrganizationId(organization.id);
    },
  });
}

export function useAddOrganizationMember(organizationId: OrganizacionActiva) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { errorTitle: "No se pudo añadir el miembro" },
    mutationFn: (input: AddOrganizationMemberInput) =>
      apiMutate<OrganizationMember | Schemas["OrganizationInvitationOut"]>(
        "POST",
        `/api/v1/organizations/${organizationId}/members`,
        input,
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: organizationKeys.members(organizationId) }),
  });
}

export function useUpdateOrganizationMember(organizationId: OrganizacionActiva) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { errorTitle: "No se pudo cambiar el miembro" },
    mutationFn: (input: UpdateOrganizationMemberInput) =>
      apiMutate<OrganizationMember>("PUT", `/api/v1/organizations/${organizationId}/members/${input.user_id}`, input),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: organizationKeys.members(organizationId) }),
  });
}
