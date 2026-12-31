"use client";

/**
 * Usuarios de la instancia: cómo entran, rol, estado y último uso, con su ficha
 * y las decisiones que se pueden tomar sobre cada uno —el rol de administrador,
 * el acceso y, sobre una cuenta ya desactivada, borrar sus datos personales.
 *
 * Todas piden confirmación en la propia fila. Dar el rol de administrador se
 * ejecutaba al primer clic; es la acción con más alcance de la pantalla y era
 * la única sin segundo paso. Anonimizar no se deshace: solo aparece cuando la
 * cuenta ya está desactivada —dos decisiones separadas— y su confirmación dice
 * qué se pierde.
 *
 * Tu propia fila solo abre la ficha: la API rechaza que alguien se quite el rol
 * o se desactive a sí mismo, y un botón que siempre responde con un error no es
 * una opción, es una trampa. Una cuenta anonimizada tampoco: no queda correo ni
 * contraseña con los que volver a entrar.
 */

import { useMemo, useState } from "react";
import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { Panel, PanelError, PanelTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumnDef } from "@/components/ui/data-table";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useSession } from "@/lib/auth";
import { formatDate, formatNumber } from "@/lib/utils";
import { LIMITE_USUARIOS, useAdminUsers, type UserRow } from "../../_hooks/use-admin-users";
import { FichaUsuario } from "../clientes/ficha-usuario";

type Accion = "rol" | "acceso" | "anonimizar" | "correo";

/** El verbo de la acción sobre esta fila, que cambia con su estado actual. */
function verbo(accion: Accion, usuario: UserRow): string {
  if (accion === "anonimizar") return "Anonimizar";
  if (accion === "correo") return "Volver a escribir";
  if (accion === "rol") return usuario.is_admin ? "Quitar administrador" : "Hacer administrador";
  return usuario.active ? "Desactivar" : "Reactivar";
}

/** Las acciones que tienen sentido sobre esta fila. */
function accionesDe(usuario: UserRow): Accion[] {
  if (!usuario.active) return ["acceso", "anonimizar"];
  return usuario.correo_suspendido ? ["correo", "rol", "acceso"] : ["rol", "acceso"];
}

const MOTIVO_SUSPENSION: Record<NonNullable<UserRow["correo_suspendido"]>, string> = {
  rebote: "Correo suspendido: su dirección rebota",
  queja: "Correo suspendido: marcó un aviso como no deseado",
};

const PROVEEDOR: Record<string, string> = { google: "Google", microsoft: "Microsoft" };

function Fecha({ valor }: { valor: string | null }) {
  return <span className="tf-tnum text-muted-foreground">{valor ? formatDate(valor) : "—"}</span>;
}

export function UsuariosCard() {
  const { user } = useSession();
  const { users, isLoading, error, refetch, toggleAdmin, cambiarAcceso } = useAdminUsers();
  // Una sola confirmación armada en toda la tabla.
  const [confirmando, setConfirmando] = useState<{ id: number; accion: Accion } | null>(null);
  const [busqueda, setBusqueda] = useState("");
  const [ficha, setFicha] = useState<number | null>(null);
  const ocupado = toggleAdmin.isPending || cambiarAcceso.isPending;
  const miId = user?.user_id;

  const visibles = useMemo(() => {
    const buscado = busqueda.trim().toLowerCase();
    if (!buscado) return users;
    return users.filter((u) => `${u.email} ${u.display_name}`.toLowerCase().includes(buscado));
  }, [users, busqueda]);

  const userColumns = useMemo<DataTableColumnDef<UserRow>[]>(() => {
    const ejecutar = (accion: Accion, usuario: UserRow) => {
      // Si falla, la confirmación sigue abierta con el motivo al lado.
      const alAcabar = { onSuccess: () => setConfirmando(null) };
      if (accion === "rol") {
        toggleAdmin.mutate({ id: usuario.id, is_admin: !usuario.is_admin }, alAcabar);
        return;
      }
      const acceso = usuario.active ? "deactivate" : "reactivate";
      const action = { anonimizar: "anonymize", correo: "restore_email", acceso } as const;
      cambiarAcceso.mutate({ id: usuario.id, action: action[accion] }, alAcabar);
    };

    return [
      {
        accessorKey: "email",
        header: "Persona",
        cell: ({ row: { original: usuario } }) =>
          usuario.anonimizada ? (
            <span className="text-muted-foreground">Cuenta anonimizada #{usuario.id}</span>
          ) : (
            <div className="min-w-0">
              <div>{usuario.email}</div>
              {usuario.display_name ? (
                <div className="text-tf-meta text-muted-foreground">{usuario.display_name}</div>
              ) : null}
            </div>
          ),
      },
      {
        id: "entrada",
        accessorFn: (usuario) => usuario.oauth_provider ?? "",
        header: "Entra con",
        cell: ({ row: { original: usuario } }) => (
          <span className="text-muted-foreground">
            {usuario.anonimizada
              ? "—"
              : usuario.oauth_provider
                ? (PROVEEDOR[usuario.oauth_provider] ?? usuario.oauth_provider)
                : "Contraseña"}
          </span>
        ),
      },
      {
        id: "rol",
        accessorKey: "is_admin",
        header: "Rol",
        cell: ({ getValue }) =>
          getValue<boolean>() ? (
            <Badge variant="outline" size="sm">
              Administrador
            </Badge>
          ) : (
            <Badge variant="secondary" size="sm">
              Usuario
            </Badge>
          ),
      },
      {
        id: "estado",
        accessorKey: "active",
        header: "Estado",
        cell: ({ row: { original: usuario } }) => (
          <>
            <Badge variant={usuario.active ? "success" : "neutral"} size="sm">
              {usuario.active ? "Activo" : "Desactivado"}
            </Badge>
            {usuario.correo_suspendido && (
              <div className="text-tf-meta text-warning mt-1">{MOTIVO_SUSPENSION[usuario.correo_suspendido]}</div>
            )}
          </>
        ),
      },
      {
        accessorKey: "created_at",
        header: "Alta",
        cell: ({ getValue }) => <Fecha valor={getValue<string | null>()} />,
      },
      {
        accessorKey: "last_login",
        header: "Último uso",
        cell: ({ getValue }) => <Fecha valor={getValue<string | null>()} />,
      },
      {
        id: "acciones",
        header: () => <span className="sr-only">Acciones</span>,
        cell: ({ row }) => {
          const usuario = row.original;
          const armada = confirmando?.id === usuario.id ? confirmando.accion : null;
          if (armada) {
            const que = verbo(armada, usuario).toLowerCase();
            const fallo = (armada === "rol" ? toggleAdmin : cambiarAcceso).error;
            return (
              <div className="flex flex-wrap items-center justify-end gap-1.5">
                {armada === "anonimizar" && (
                  <span className="text-tf-meta text-destructive">
                    Borra sus datos personales y no se puede deshacer.
                  </span>
                )}
                <Button
                  variant="destructive"
                  size="sm"
                  disabled={ocupado}
                  aria-label={`Confirmar: ${que} a ${usuario.email}`}
                  onClick={() => ejecutar(armada, usuario)}
                >
                  Sí, {que}
                </Button>
                <Button variant="ghost" size="sm" onClick={() => setConfirmando(null)}>
                  Cancelar
                </Button>
                {fallo && (
                  <div className="max-w-md basis-full text-left whitespace-normal">
                    <ErrorDeAccion error={fallo} accion={`${que} a ${usuario.email}`} />
                  </div>
                )}
              </div>
            );
          }
          const mia = usuario.id === miId;
          return (
            <div className="flex items-center justify-end gap-1">
              {mia && <span className="text-tf-meta text-muted-foreground">Tu cuenta</span>}
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Ver ficha de ${usuario.email || `la cuenta anonimizada #${usuario.id}`}`}
                onClick={() => setFicha(usuario.id)}
              >
                Ver ficha
              </Button>
              {(mia || usuario.anonimizada ? [] : accionesDe(usuario)).map((accion) => (
                <Button
                  key={accion}
                  variant="ghost"
                  size="sm"
                  disabled={ocupado}
                  aria-label={`${verbo(accion, usuario)} a ${usuario.email}`}
                  onClick={() => {
                    toggleAdmin.reset();
                    cambiarAcceso.reset();
                    setConfirmando({ id: usuario.id, accion });
                  }}
                >
                  {verbo(accion, usuario)}
                </Button>
              ))}
            </div>
          );
        },
        enableSorting: false,
      },
    ];
  }, [toggleAdmin, cambiarAcceso, confirmando, ocupado, miId]);

  return (
    <Panel>
      <PanelTitle as="h2" title="Usuarios" hint="Cómo entra, rol, estado y último uso de cada persona" />
      {isLoading ? (
        <div className="space-y-3">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      ) : error ? (
        <PanelError variant="inline" title="No se pudieron cargar los usuarios" error={error} onRetry={refetch} />
      ) : (
        <>
          <Input
            type="search"
            data-search-input
            aria-label="Buscar usuarios por correo o nombre"
            placeholder="Buscar por correo o nombre"
            value={busqueda}
            onChange={(e) => setBusqueda(e.target.value)}
            className="mb-3 w-full sm:w-72"
          />
          <DataTable
            columns={userColumns}
            data={visibles}
            rowNoun="usuarios"
            initialSorting={[{ id: "email", desc: false }]}
            emptyMessage={
              users.length === 0 ? "Aún no hay usuarios en esta instancia." : "Nadie coincide con la búsqueda."
            }
          />
          {users.length >= LIMITE_USUARIOS && (
            <p className="text-tf-meta text-warning mt-3">
              Se cargan {formatNumber(LIMITE_USUARIOS)} usuarios como mucho: puede haber más que no salgan aquí ni en la
              búsqueda.
            </p>
          )}
          <p className="text-tf-meta text-muted-foreground mt-3 max-w-prose">
            Desactivar a alguien revoca además sus sesiones abiertas y sus claves de API, y le quita el rol de
            administrador. Se puede reactivar, pero sin ese rol; si su correo sigue en OAUTH_ADMIN_EMAILS, lo recupera
            al entrar con Google. Anonimizar, solo sobre una cuenta desactivada, borra sus datos para siempre. A quien
            le rebota el correo o lo marca como no deseado se le deja de escribir; «Volver a escribir» lo deshace.
          </p>
        </>
      )}
      <FichaUsuario userId={ficha} onClose={() => setFicha(null)} />
    </Panel>
  );
}
