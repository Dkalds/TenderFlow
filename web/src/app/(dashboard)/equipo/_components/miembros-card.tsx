"use client";

/**
 * Organización activa: selector, alta de miembros y tabla del equipo. El
 * formulario de alta vive en `anadir-miembro-form.tsx`.
 *
 * Salió de `page.tsx` en el troceado de S7 (allowlist de `max-lines`). La
 * tarjeta se lleva el selector porque cambiar de organización cambia justo lo
 * que hay debajo: quién está dentro y qué puede hacer.
 */

import dynamic from "next/dynamic";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import { Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  type OrganizacionActiva,
  type Organization,
  type OrganizationMember,
  useOrganizationMembers,
  useUpdateOrganizationMember,
} from "@/hooks/use-organization";
import { organizationKeys } from "@/lib/query-keys";
import { ROLE_LABELS, STATUS_LABELS, type RolAsignable } from "../_lib/etiquetas";

// El alta solo la ve quien gestiona, y solo se sabe en el navegador (depende de
// la organización activa): con react-hook-form y zod no tiene por qué viajar en
// el First Load de quien no la va a ver. El hueco calca el formulario.
const AnadirMiembroForm = dynamic(() => import("./anadir-miembro-form").then((modulo) => modulo.AnadirMiembroForm), {
  ssr: false,
  loading: () => (
    <div className="border-divider flex flex-wrap items-end gap-2 border-b pb-4" aria-hidden="true">
      <div className="min-w-56 flex-1 space-y-1.5">
        <Skeleton className="h-4 w-36" />
        <Skeleton className="h-9 w-full" />
      </div>
      <div className="space-y-1.5">
        <Skeleton className="h-4 w-10" />
        <Skeleton className="h-9 w-40" />
      </div>
      <Skeleton className="h-9 w-20" />
    </div>
  ),
});

function MemberRow({
  member,
  organizationId,
  canManage,
}: {
  member: OrganizationMember;
  organizationId: number;
  canManage: boolean;
}) {
  const updateMember = useUpdateOrganizationMember(organizationId);
  const isOwner = member.role === "owner";

  const changeRole = async (role: RolAsignable) => {
    try {
      await updateMember.mutateAsync({ user_id: member.user_id, role, status: member.status });
    } catch {
      // El aviso lo da el global de mutaciones, con el meta.errorTitle del hook (D6).
    }
  };

  const changeStatus = async (status: "active" | "revoked") => {
    try {
      await updateMember.mutateAsync({ user_id: member.user_id, role: member.role, status });
      toast.success(status === "active" ? "Miembro reactivado" : "Miembro revocado");
    } catch {
      // El aviso lo da el global de mutaciones, con el meta.errorTitle del hook (D6).
    }
  };

  return (
    <TableRow>
      <TableCell>
        <div className="flex flex-wrap items-center gap-2 font-medium">
          {member.display_name ?? `Usuario ${member.user_id}`}
          {/* Activo es lo normal: solo se escribe el estado que no lo es. */}
          {member.status !== "active" && (
            <Badge variant="outline" size="sm">
              {STATUS_LABELS[member.status]}
            </Badge>
          )}
        </div>
        <div className="text-tf-meta text-muted-foreground">{member.email ?? "—"}</div>
      </TableCell>
      <TableCell>
        {canManage && !isOwner ? (
          <Select value={member.role} onValueChange={(value) => void changeRole(value as RolAsignable)}>
            <SelectTrigger
              className="text-tf-meta h-8 w-36"
              aria-label={`Rol de ${member.display_name ?? member.email ?? `Usuario ${member.user_id}`}`}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="admin">Administrador</SelectItem>
              <SelectItem value="member">Miembro</SelectItem>
              <SelectItem value="viewer">Solo lectura</SelectItem>
            </SelectContent>
          </Select>
        ) : (
          <Badge variant={isOwner ? "outline" : "secondary"} size="sm">
            {ROLE_LABELS[member.role]}
          </Badge>
        )}
      </TableCell>
      <TableCell className="text-right">
        {canManage && !isOwner && (
          <Button
            variant="ghost"
            size="sm"
            disabled={updateMember.isPending}
            onClick={() => void changeStatus(member.status === "active" ? "revoked" : "active")}
          >
            {member.status === "active" ? "Revocar" : "Reactivar"}
          </Button>
        )}
      </TableCell>
    </TableRow>
  );
}

export function MiembrosCard({
  organizations,
  estadoOrganizaciones = "listo",
  activeOrganization,
  activeOrganizationId,
  onSelectOrganization,
  canManage,
}: {
  organizations: Organization[];
  /** Sin el listado no se sabe qué organización es, y «no hay miembros» sería mentira. */
  estadoOrganizaciones?: "cargando" | "error" | "listo";
  activeOrganization: Organization | undefined;
  activeOrganizationId: OrganizacionActiva;
  onSelectOrganization: (id: number | null) => void;
  canManage: boolean;
}) {
  // El fallo se pinta abajo con PanelError: sin toast además.
  const members = useOrganizationMembers(activeOrganizationId, { errorEnLinea: true });
  const rows = members.data ?? [];
  const queryClient = useQueryClient();

  if (!activeOrganization && estadoOrganizaciones === "error") {
    return (
      <PanelError
        title="No se pudo cargar tu organización"
        message="Sin ella no podemos enseñarte quién está en tu equipo."
        onRetry={() => void queryClient.invalidateQueries({ queryKey: organizationKeys.all })}
      />
    );
  }

  return (
    <Panel>
      {/* En móvil el selector ocupa su propia línea entera, no el hueco de `actions`. */}
      <div className="mb-3 flex flex-col gap-2 md:flex-row md:items-center md:justify-between">
        <PanelTitle title="Organización activa" as="h2" className="mb-0" />
        <Select
          value={activeOrganizationId ? String(activeOrganizationId) : ""}
          onValueChange={(value) => onSelectOrganization(value ? Number(value) : null)}
        >
          {/* Un combobox se nombra por lo que elige, no por lo que tiene
              elegido: sin `aria-label` su nombre era el valor, y con una
              organización activa que aún no está en la lista (la carga llega
              después), ni eso — axe `button-name`, crítico. */}
          <SelectTrigger className="md:w-72" aria-label="Organización activa">
            <SelectValue
              placeholder={estadoOrganizaciones === "cargando" ? "Cargando…" : "Selecciona una organización"}
            />
          </SelectTrigger>
          <SelectContent>
            {organizations.map((organization) => (
              <SelectItem key={organization.id} value={String(organization.id)}>
                {organization.name} · {ROLE_LABELS[organization.role]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div className="space-y-4">
        {activeOrganization?.is_personal ? (
          <p role="note" className="text-tf-body text-muted-foreground max-w-[62ch]">
            Esta es tu organización personal: solo la ves tú y no admite más miembros.
          </p>
        ) : !activeOrganization && estadoOrganizaciones === "listo" ? (
          <PanelEmpty
            size="linea"
            title="Elige una organización para ver su equipo"
            hint="El selector de arriba tiene las tuyas."
          />
        ) : (
          <>
            {canManage && activeOrganizationId != null && <AnadirMiembroForm organizationId={activeOrganizationId} />}
            {members.isLoading || !activeOrganization ? (
              <div className="grid gap-3">
                <Skeleton className="h-10 w-full" />
                <Skeleton className="h-10 w-full" />
              </div>
            ) : members.error ? (
              <PanelError
                variant="inline"
                title="No se pudieron cargar los miembros"
                error={members.error}
                onRetry={() => void members.refetch()}
              />
            ) : rows.length === 0 ? (
              <PanelEmpty
                size="sm"
                title="Todavía no hay miembros en esta organización"
                hint={
                  canManage
                    ? "Añade el primero con su correo."
                    : "Quien administre la organización puede añadir miembros."
                }
              />
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Persona</TableHead>
                    <TableHead>Rol</TableHead>
                    <TableHead className="text-right">Acciones</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((member) => (
                    <MemberRow
                      key={member.user_id}
                      member={member}
                      organizationId={activeOrganizationId as number}
                      canManage={canManage}
                    />
                  ))}
                </TableBody>
              </Table>
            )}
          </>
        )}
      </div>
    </Panel>
  );
}
