"use client";

/**
 * Qué han hecho los administradores: quién cambió un rol, concedió un acceso,
 * revocó una clave, tocó el diccionario o decidió un duplicado.
 *
 * Todo eso ya se registraba, pero solo se podía leer en la base. Junto al
 * rastro va la comprobación de que nadie lo ha alterado: recorre el registro
 * entero, así que se pide con un botón.
 *
 * El nombre es el vigente de la cuenta; una cuenta anonimizada se queda como
 * «Usuario #id», sin inventarle nombre.
 */

import { Aviso, Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Pista } from "@/components/ui/pista";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDateTime, formatNumber } from "@/lib/utils";
import {
  useAuditoriaAdministracion,
  useVerificarRegistro,
  type AccionAdministracion,
} from "../../_hooks/use-admin-auditoria";
import { useAdminUsers } from "../../_hooks/use-admin-users";
import { detalleLegible, etiquetaAccion } from "../../_lib/eventos-administracion";

function quien(accion: AccionAdministracion): string {
  if (accion.actor) return accion.actor;
  return accion.actor_user_id != null ? `Usuario #${accion.actor_user_id}` : "Sin identificar";
}

function ResultadoVerificacion({ verificar }: { verificar: ReturnType<typeof useVerificarRegistro> }) {
  const { data } = verificar;
  if (!data) return null;
  if (data.valid) {
    return (
      <Aviso tone="success" role="status" className="mb-3">
        El registro está íntegro: {formatNumber(data.checked)} eventos comprobados.
      </Aviso>
    );
  }
  // `null` es «no se pudo comprobar»: no es lo mismo que un registro alterado.
  const alterado = data.valid === false;
  return (
    <Aviso
      tone={alterado ? "danger" : "warning"}
      title={alterado ? "El registro no cuadra" : "No se pudo comprobar el registro"}
      className="mb-3"
    >
      {data.first_tampered_id != null
        ? `El primer evento que no coincide con su firma es el ${data.first_tampered_id}. Hay que investigar si se modificó fuera de la aplicación.`
        : null}
      {data.error ? <span className="block text-tf-meta">{data.error}</span> : null}
    </Aviso>
  );
}

export function AuditoriaCard() {
  const rastro = useAuditoriaAdministracion();
  const verificar = useVerificarRegistro();
  const { acciones } = rastro;
  // `user:7` no dice a quién se tocó: es la misma lista que pinta «Usuarios»,
  // ya en caché. Una cuenta anonimizada se queda con su número.
  const { users } = useAdminUsers();
  const correoDe = new Map(users.filter((u) => u.email).map((u) => [`user:${u.id}`, u.email]));

  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="Actividad de administración"
        hint="Lo que han hecho los administradores, lo último primero"
        actions={
          <Button
            variant="outline"
            size="sm"
            disabled={verificar.isPending}
            onClick={() => verificar.mutate()}
          >
            {verificar.isPending ? "Comprobando…" : "Comprobar integridad"}
          </Button>
        }
      />
      <ResultadoVerificacion verificar={verificar} />
      {rastro.isPending ? (
        <Skeleton className="h-40 w-full" />
      ) : rastro.isError ? (
        <PanelError
          variant="inline"
          title="No se pudo cargar la actividad"
          error={rastro.error}
          onRetry={() => void rastro.refetch()}
        />
      ) : acciones.length === 0 ? (
        <PanelEmpty
          size="sm"
          title="Todavía no hay nada registrado"
          hint="Aquí quedan los cambios de rol, los accesos, las claves revocadas y las decisiones sobre los datos."
        />
      ) : (
        <>
          <Table>
            <caption className="sr-only">Actividad de administración</caption>
            <TableHeader>
              <TableRow>
                <TableHead className="whitespace-nowrap">Cuándo</TableHead>
                <TableHead>Quién</TableHead>
                <TableHead>Qué</TableHead>
                <TableHead>Sobre</TableHead>
                <TableHead>Detalle</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {acciones.map((accion) => (
                <TableRow key={accion.id}>
                  <TableCell className="tf-tnum whitespace-nowrap text-tf-meta">
                    <time dateTime={accion.ts}>{formatDateTime(accion.ts)}</time>
                  </TableCell>
                  <TableCell>{quien(accion)}</TableCell>
                  <TableCell>
                    {etiquetaAccion(accion.event_type)}
                    {accion.outcome === "failure" && (
                      <Badge variant="outline" size="sm" className="ml-1.5">
                        No se completó
                      </Badge>
                    )}
                  </TableCell>
                  <TableCell className="text-tf-meta text-muted-foreground">
                    {correoDe.get(accion.resource ?? "") ?? (
                      <span className="font-mono">{accion.resource ?? "—"}</span>
                    )}
                  </TableCell>
                  <TableCell className="max-w-72 font-mono text-tf-micro text-muted-foreground">
                    <Pista contenido={detalleLegible(accion.detail)}>
                      <span className="block truncate">{detalleLegible(accion.detail) || "—"}</span>
                    </Pista>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {rastro.hasNextPage && (
            <Button
              variant="outline"
              size="sm"
              className="mt-3"
              disabled={rastro.isFetchingNextPage}
              onClick={() => void rastro.fetchNextPage()}
            >
              {rastro.isFetchingNextPage ? "Cargando…" : "Cargar más"}
            </Button>
          )}
        </>
      )}
    </Panel>
  );
}
