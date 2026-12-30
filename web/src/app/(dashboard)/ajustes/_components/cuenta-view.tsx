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
import { EnlaceIr, PanelError } from "@/components/console/panel";
import { iniciales } from "@/components/pursuits/pursuit-presenters";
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
import { BloqueAjuste } from "./bloque-ajuste";

function QuienEres({ cuenta }: { cuenta: MyAccount }) {
  const cambiar = useCambiarNombre();
  const form = useForm({
    resolver: zodResolver(miNombre.esquema),
    values: { display_name: cuenta.display_name ?? "" },
  });
  const { errors, isDirty } = form.formState;

  return (
    <BloqueAjuste
      titulo="Quién eres"
      explicacion={
        <>
          <p>Tu nombre es el que ve tu equipo en las oportunidades y los comentarios.</p>
          <p>El correo identifica tu cuenta y es adonde llegan los avisos. No se puede cambiar.</p>
        </>
      }
    >
      <div className="border-divider flex items-center gap-3 border-b pb-4">
        <span
          aria-hidden="true"
          className="bg-accent text-accent-foreground font-display text-tf-title grid size-12 flex-none place-items-center rounded-full font-semibold"
        >
          {iniciales(cuenta.display_name || cuenta.email)}
        </span>
        <div className="min-w-0">
          {cuenta.display_name && (
            <p className="font-display text-tf-title font-semibold break-words">{cuenta.display_name}</p>
          )}
          <p className="text-tf-body text-muted-foreground break-all">{cuenta.email ?? "Sin correo"}</p>
        </div>
      </div>
      <form className="mt-4 space-y-3" noValidate onSubmit={form.handleSubmit((valores) => cambiar.mutate(valores))}>
        <Field label="Nombre" htmlFor="cuenta-nombre" error={errors.display_name?.message}>
          <Input id="cuenta-nombre" autoComplete="name" className="max-w-sm" {...form.register("display_name")} />
        </Field>
        <ErrorDeAccion error={cambiar.error} accion="cambiar tu nombre" />
        <Button type="submit" size="sm" disabled={!isDirty || cambiar.isPending}>
          {cambiar.isPending ? "Guardando…" : "Guardar nombre"}
        </Button>
      </form>
    </BloqueAjuste>
  );
}

function Metodo({ nombre, estado, activo }: { nombre: string; estado: string; activo: boolean }) {
  return (
    <li className="flex items-center justify-between gap-3 py-3 first:pt-0 last:pb-0">
      <span className="text-tf-body font-medium">{nombre}</span>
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
    <BloqueAjuste
      titulo="Cómo entras"
      explicacion="Lo que abre tu cuenta."
      lateral={<EnlaceIr href="/ajustes?vista=seguridad">Cambiarlo en Seguridad</EnlaceIr>}
    >
      <ul className="divide-divider divide-y">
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
    </BloqueAjuste>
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
