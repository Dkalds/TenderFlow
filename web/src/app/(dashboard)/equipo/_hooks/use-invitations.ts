"use client";

/**
 * Invitaciones pendientes de una organización.
 *
 * Vive aquí y no en `hooks/use-organization.ts` porque solo lo consume
 * `/equipo`: es la pantalla donde se invita, se reenvía y se revoca. Los tipos
 * salen del cliente generado (`Schemas[...]`), no de una forma escrita a mano.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { organizationKeys } from "@/lib/query-keys";

export type OrganizationInvitation = Schemas["OrganizationInvitationOut"];

/** Clave de caché propia: `organizationKeys` no la declara y no es su fichero. */
const invitationKeys = {
  list: (organizationId: number | null) => [...organizationKeys.members(organizationId), "invitations"] as const,
};

export function useOrganizationInvitations(organizationId: number | null, enabled: boolean) {
  return useQuery({
    queryKey: invitationKeys.list(organizationId),
    queryFn: () => fetchWithAuth<OrganizationInvitation[]>(`/api/v1/organizations/${organizationId}/invitations`),
    select: (invitations) => (Array.isArray(invitations) ? invitations : []),
    // Solo owner/admin pueden leerlas: pedirlas como `member` daría un 403 en
    // cada carga de la pantalla, ruido sin ninguna información nueva.
    enabled: organizationId != null && enabled,
    staleTime: 30_000,
    // El fallo lo pinta la tarjeta (`PanelError`), no un toast encima.
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * Invalida a la vez miembros e invitaciones.
 *
 * Las dos listas cambian con la misma acción: al aceptarse una invitación, la
 * fila desaparece de una y aparece en la otra. Refrescar solo una dejaba la
 * pantalla mostrando a la misma persona dos veces.
 */
function useInvalidateTeam(organizationId: number | null) {
  const queryClient = useQueryClient();
  return async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: organizationKeys.members(organizationId) }),
      queryClient.invalidateQueries({ queryKey: invitationKeys.list(organizationId) }),
    ]);
  };
}

export interface ResultadoInvitar {
  /** Ya tenían cuenta: están en el equipo desde ahora. */
  entran: string[];
  invitados: string[];
  /** De los invitados, a quién no le salió el correo: la invitación existe, pero no lo sabe. */
  sinCorreo: string[];
  fallos: { correo: string; motivo: string }[];
}

export type Invitadas = Omit<ResultadoInvitar, "fallos">;

/**
 * Invita a varias personas de una vez. No lanza: cada correo vuelve con lo que le pasó,
 * y los que fallan se quedan en el formulario.
 */
export function useInvitarVarias(organizationId: number) {
  const invalidate = useInvalidateTeam(organizationId);
  return useMutation({
    meta: META_ERROR_EN_LINEA,
    mutationFn: async ({ correos, role }: { correos: readonly string[]; role: OrganizationInvitation["role"] }) => {
      const resultado: ResultadoInvitar = { entran: [], invitados: [], sinCorreo: [], fallos: [] };
      // De uno en uno: la cuota diaria se cuenta fila a fila, y en paralelo se pasaría.
      for (const [i, email] of correos.entries()) {
        try {
          const alta = await apiMutate<Schemas["OrganizationMembershipOut"] | OrganizationInvitation>(
            "POST",
            `/api/v1/organizations/${organizationId}/members`,
            { email, role },
          );
          // Una invitación tiene `id`; una membresía, no.
          const invitada = alta && "id" in alta;
          (invitada ? resultado.invitados : resultado.entran).push(email);
          if (invitada && alta.email_sent === false) resultado.sinCorreo.push(email);
        } catch (error) {
          const motivo = error instanceof Error ? error.message : "No se pudo invitar.";
          const agotada = error instanceof ApiError && error.status === 429;
          const sinEnviar = agotada ? correos.slice(i) : [email];
          resultado.fallos.push(...sinEnviar.map((correo) => ({ correo, motivo })));
          if (agotada) break;
        }
      }
      return resultado;
    },
    onSuccess: invalidate,
  });
}

export function useResendInvitation(organizationId: number | null) {
  const queryClient = useQueryClient();
  const invalidate = useInvalidateTeam(organizationId);
  return useMutation({
    meta: { errorTitle: "No se pudo reenviar la invitación" },
    mutationFn: (invitationId: number) =>
      apiMutate<OrganizationInvitation>(
        "POST",
        `/api/v1/organizations/${organizationId}/invitations/${invitationId}/resend`,
      ),
    // Reenviar anula la invitación y crea otra, con otro id: se cambia en el sitio
    // para que quien la está mirando no se quede sin ella mientras se relee la lista.
    onSuccess: (nueva, vieja) => {
      queryClient.setQueryData<OrganizationInvitation[]>(invitationKeys.list(organizationId), (lista) =>
        lista?.map((una) => (una.id === vieja ? nueva : una)),
      );
      void invalidate();
    },
  });
}

export function useRevokeInvitation(organizationId: number | null) {
  const invalidate = useInvalidateTeam(organizationId);
  return useMutation({
    meta: { errorTitle: "No se pudo revocar la invitación" },
    mutationFn: (invitationId: number) =>
      apiMutate<{ status: string }>("DELETE", `/api/v1/organizations/${organizationId}/invitations/${invitationId}`),
    onSuccess: invalidate,
  });
}
