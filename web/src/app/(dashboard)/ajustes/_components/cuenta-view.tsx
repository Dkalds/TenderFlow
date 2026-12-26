"use client";

/**
 * Cuenta — quién eres para TenderFlow y con qué entras.
 *
 * El nombre es el que ven los compañeros en oportunidades, menciones y
 * auditoría; se fijaba en el registro y después no había dónde corregirlo. El
 * correo es de solo lectura: es la identidad de la cuenta, y cambiarlo pediría
 * verificar el nuevo.
 */

import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { EnlaceIr, Panel, PanelError, PanelTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useCambiarNombre, useMiCuenta } from "@/hooks/use-ajustes";
import type { MyAccount } from "@/lib/api-types";
import { useSession } from "@/lib/auth";
import { miNombre } from "@/lib/forms/esquemas";
import { nombreDeProveedor } from "../_lib/proveedores";

function QuienEres({ cuenta }: { cuenta: MyAccount }) {
  const cambiar = useCambiarNombre();
  const form = useForm({
    resolver: zodResolver(miNombre.esquema),
    values: { display_name: cuenta.display_name ?? "" },
  });
  const { errors, isDirty } = form.formState;

  return (
    <Panel>
      <PanelTitle title="Quién eres" as="h2" />
      <form className="space-y-4" noValidate onSubmit={form.handleSubmit((valores) => cambiar.mutate(valores))}>
        <Field
          label="Nombre"
          htmlFor="cuenta-nombre"
          hint="Es el que ve tu equipo en las oportunidades y los comentarios."
          error={errors.display_name?.message}
        >
          <Input id="cuenta-nombre" autoComplete="name" className="max-w-sm" {...form.register("display_name")} />
        </Field>
        <div>
          <p className="text-tf-meta font-medium">Correo</p>
          <p className="mt-1 text-tf-body break-all">{cuenta.email ?? "Sin correo"}</p>
          <p className="mt-1 text-tf-meta text-muted-foreground">
            Identifica tu cuenta y es adonde llegan los avisos. No se puede cambiar.
          </p>
        </div>
        <ErrorDeAccion error={cambiar.error} accion="cambiar tu nombre" />
        <Button type="submit" size="sm" disabled={!isDirty || cambiar.isPending}>
          {cambiar.isPending ? "Guardando…" : "Guardar nombre"}
        </Button>
      </form>
    </Panel>
  );
}

function Metodo({ nombre, estado, activo }: { nombre: string; estado: string; activo: boolean }) {
  return (
    <li className="flex items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0">
      <span className="text-tf-body">{nombre}</span>
      <Badge variant={activo ? "success" : "outline"} size="sm">
        {estado}
      </Badge>
    </li>
  );
}

function ComoEntras({ cuenta }: { cuenta: MyAccount }) {
  const { user } = useSession();
  const dosPasos = user?.mfa_required === true;
  return (
    <Panel>
      <PanelTitle title="Cómo entras" as="h2" />
      <ul className="divide-y divide-divider">
        <Metodo
          nombre="Correo y contraseña"
          estado={cuenta.has_password ? "Activo" : "Sin contraseña"}
          activo={cuenta.has_password}
        />
        {cuenta.oauth_provider && (
          <Metodo nombre={nombreDeProveedor(cuenta.oauth_provider)} estado="Vinculado" activo />
        )}
        <Metodo nombre="Verificación en dos pasos" estado={dosPasos ? "Activa" : "Desactivada"} activo={dosPasos} />
      </ul>
      <EnlaceIr href="/ajustes?vista=seguridad" className="mt-3">
        Cambiarlo en Seguridad
      </EnlaceIr>
    </Panel>
  );
}

export default function CuentaView() {
  const { data, isPending, error, refetch } = useMiCuenta();

  if (isPending) return <Skeleton className="h-64 w-full rounded-xl" />;
  if (error) {
    return <PanelError title="No se pudo cargar tu cuenta" error={error} onRetry={() => void refetch()} />;
  }

  return (
    <div className="space-y-4">
      <QuienEres cuenta={data} />
      <ComoEntras cuenta={data} />
      <EnlaceIr href="/ajustes?vista=privacidad">Descargar tus datos o eliminar la cuenta, en Privacidad</EnlaceIr>
    </div>
  );
}
