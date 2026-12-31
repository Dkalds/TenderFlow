"use client";

/**
 * Tu nombre y tu cargo, y cómo los ve el equipo mientras los escribes.
 *
 * El correo es de solo lectura: es la identidad de la cuenta, y cambiarlo
 * pediría verificar el nuevo.
 */

import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { Panel, PanelTitle } from "@/components/console/panel";
import { iniciales } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { AYUDA_CAMPO, ETIQUETA_CAMPO, Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useGuardarMisDatos } from "@/hooks/use-ajustes";
import type { MyAccount } from "@/lib/api-types";
import { misDatos } from "@/lib/forms/esquemas";

export function Tu({ cuenta }: { cuenta: MyAccount }) {
  const guardar = useGuardarMisDatos();
  const form = useForm({
    resolver: zodResolver(misDatos.esquema),
    values: { display_name: cuenta.display_name ?? "", cargo: cuenta.cargo ?? "" },
  });
  const { errors, isDirty } = form.formState;
  const { display_name: nombre, cargo } = useWatch({ control: form.control });

  return (
    <>
      <Panel>
        <PanelTitle as="h2" title="Tú" />
        <form className="space-y-3" noValidate onSubmit={form.handleSubmit((valores) => guardar.mutate(valores))}>
          <Field label="Nombre" htmlFor="cuenta-nombre" error={errors.display_name?.message}>
            <Input id="cuenta-nombre" autoComplete="name" {...form.register("display_name")} />
          </Field>
          <Field label="Cargo" htmlFor="cuenta-cargo" error={errors.cargo?.message}>
            <Input
              id="cuenta-cargo"
              autoComplete="organization-title"
              placeholder="Por ejemplo, responsable de preventa"
              {...form.register("cargo")}
            />
          </Field>
          <div>
            <p className={ETIQUETA_CAMPO}>Correo</p>
            <p className="text-tf-body mt-1 break-all">{cuenta.email ?? "Sin correo"}</p>
            <p className={`${AYUDA_CAMPO} mt-0.5`}>Identifica tu cuenta y es adonde llegan los avisos.</p>
          </div>
          <ErrorDeAccion error={guardar.error} accion="cambiar tus datos" />
          <Button type="submit" disabled={!isDirty || guardar.isPending}>
            {guardar.isPending ? "Guardando…" : "Guardar"}
          </Button>
        </form>
      </Panel>
      <Panel>
        <PanelTitle as="h2" title="Así te ve tu equipo" />
        <div className="bg-muted flex items-center gap-3 rounded-md p-3">
          <span
            aria-hidden="true"
            className="bg-accent text-accent-foreground font-display text-tf-title grid size-12 flex-none place-items-center rounded-full font-semibold"
          >
            {iniciales(nombre || cuenta.email)}
          </span>
          <div className="min-w-0">
            <p className="text-tf-lede font-semibold break-words">{nombre?.trim() || "Sin nombre"}</p>
            <p className="text-tf-body text-muted-foreground break-words">{cargo?.trim() || "Sin cargo"}</p>
          </div>
        </div>
      </Panel>
    </>
  );
}
