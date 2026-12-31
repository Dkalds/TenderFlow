"use client";

/**
 * Panel lateral de edición de una regla existente.
 *
 * «Probar regla» vive aquí y no en el hook de la página a propósito: es una
 * mutación de solo lectura (`POST …/preview`) cuyo resultado no sale de este
 * panel y muere al cerrarlo. Subirla al estado de la pantalla obligaría a
 * limpiarla a mano cada vez que cambia la regla en edición.
 *
 * Los valores viven en react-hook-form con el esquema de `WatchlistRuleBody`
 * (S7.2): «Probar regla» y «Guardar cambios» validan antes de llamar a la API,
 * y un importe o un plazo imposibles se explican debajo de su campo.
 */

import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Mail } from "lucide-react";
import { Aviso } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { reglaFormulario } from "@/lib/forms/esquemas";
import { usePreviewRegla } from "../_hooks/use-preview-regla";
import { formStateToBody, ruleToFormState, tieneCriterio } from "../_hooks/use-watchlist-rules";
import type { ApiRule, CatalogosCodificados, RuleBody, RuleFormState } from "../_hooks/watchlist-rule-types";
import { RuleFormFields, type RuleFormErrors } from "./rule-form-fields";
import { VistaPreviaRuido } from "./vista-previa-ruido";

export function EditRuleSheet({
  rule,
  ccaaList,
  tecnologiaList,
  catalogos,
  onClose,
  onSave,
  saving,
}: {
  /** La regla en edición: la hoja se monta para abrirla y se desmonta al cerrar. */
  rule: ApiRule;
  ccaaList: string[];
  tecnologiaList?: string[];
  catalogos?: CatalogosCodificados;
  onClose: () => void;
  onSave: (id: number, cambio: Partial<RuleBody>) => void;
  saving: boolean;
}) {
  // Inicializado desde `rule` -- el llamador remonta este componente con
  // `key={rule?.id}` cuando cambia la regla en edición, así que no hace
  // falta sincronizar con un efecto (evita cascading renders).
  const formulario = useForm<RuleFormState>({
    resolver: zodResolver(reglaFormulario),
    defaultValues: ruleToFormState(rule),
  });
  // `defaultValues` trae todas las claves, así que lo observado está completo
  // aunque el tipo de `useWatch` lo declare parcial.
  const form = useWatch({ control: formulario.control }) as RuleFormState;
  const { errors, isSubmitted } = formulario.formState;
  const errores: RuleFormErrors = Object.fromEntries(
    Object.entries(errors).map(([campo, error]) => [campo, error?.message]),
  );
  const previewMut = usePreviewRegla(rule.organization_id, rule);
  // La abre un estado de la página y no un disparador: Radix no sabe a quién
  // devolver el foco al cerrar y lo dejaba en `body`. Vuelve al botón «Editar».
  const [abridor] = useState(() => document.activeElement);

  /** Aplica el parche; tras el primer intento, revalida al escribir. */
  const cambiar = (patch: Partial<RuleFormState>) => {
    previewMut.reset();
    for (const [campo, valor] of Object.entries(patch) as [keyof RuleFormState, string][]) {
      formulario.setValue(campo, valor, { shouldDirty: true, shouldValidate: isSubmitted });
    }
  };
  // «Cataluña o Valencia» y compañía no tienen campo aquí: se conservan, y bastan como criterio.
  const conListas = [rule.ccaas, rule.provincias, rule.cpvs, rule.tecnologias].some((lista) => lista?.length);
  const incompleta = !tieneCriterio(form) && !conListas;
  const extrasDe = (cuerpo: ReturnType<typeof formStateToBody>) => ({
    ...cuerpo,
    nombre: cuerpo.nombre ?? rule.nombre ?? null,
    ...(rule.ccaas?.length ? { ccaas: rule.ccaas } : {}),
    ...(rule.provincias?.length ? { provincias: rule.provincias } : {}),
    ...(rule.cpvs?.length ? { cpvs: rule.cpvs } : {}),
    ...(rule.tecnologias?.length ? { tecnologias: rule.tecnologias } : {}),
    ...(rule.excluir_organos?.length ? { excluir_organos: rule.excluir_organos } : {}),
    ...(rule.excluir_cpvs?.length ? { excluir_cpvs: rule.excluir_cpvs } : {}),
    ...(rule.webhook_id != null ? { webhook_id: rule.webhook_id } : {}),
  });
  const probar = () =>
    formulario.handleSubmit((valores) => previewMut.mutate(extrasDe(formStateToBody(valores, rule.active))))();
  const guardar = () =>
    formulario.handleSubmit((valores) => {
      // La pausa no se edita aquí y puede haber cambiado con la hoja abierta: vale la de la lista.
      const { active: _active, ...cambio } = extrasDe(formStateToBody(valores, rule.active));
      onSave(rule.id, cambio);
    })();

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent
        side="right"
        className="w-full overflow-y-auto sm:max-w-lg"
        onCloseAutoFocus={(evento) => {
          evento.preventDefault();
          if (abridor instanceof HTMLElement) abridor.focus();
        }}
      >
        <SheetHeader>
          <SheetTitle>Editar regla</SheetTitle>
          <SheetDescription>
            Usa «Probar regla» para comparar el volumen y ver qué adjudicaciones de empresas vigiladas quedarían fuera.
            Nada cambia hasta que guardes.
          </SheetDescription>
        </SheetHeader>
        <div className="mt-6 space-y-4">
          <Aviso tone="info" icon={Mail} role="note">
            {rule.email ? (
              <>
                Entrega por email a <span className="font-medium">{rule.email}</span>
              </>
            ) : (
              "Sin email de entrega: solo notificaciones en Outvey."
            )}
          </Aviso>

          <RuleFormFields
            value={form}
            onChange={cambiar}
            errores={errores}
            ccaaList={ccaaList}
            tecnologiaList={tecnologiaList}
            catalogos={catalogos}
            idPrefix="edit-wl"
          />
          {form.banda_min && (
            <p className="text-tf-meta text-muted-foreground">
              {rule.visibility === "organization"
                ? "Banda corporativa: usa los criterios de la organización, sin perfiles personales."
                : "Banda de tu Radar: usa tu perfil de esta organización o, si no tienes uno, sus criterios."}
            </p>
          )}

          <div className="flex flex-wrap items-center gap-3">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={probar}
              disabled={incompleta || previewMut.isPending}
            >
              Probar regla
            </Button>
            {previewMut.isPending && <span className="text-tf-meta text-muted-foreground">Calculando…</span>}
            {previewMut.isError && (
              <span role="alert" className="text-tf-meta text-destructive">
                No se pudo probar la regla. Vuelve a intentarlo.
              </span>
            )}
          </div>
          {/* F5.5 — el conteo de hoy y la serie de las últimas semanas, con
              el aviso de ruido que decide la API. */}
          {previewMut.isSuccess && <VistaPreviaRuido preview={previewMut.data} />}

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              Cancelar
            </Button>
            <Button type="button" disabled={incompleta || saving} onClick={guardar}>
              Guardar cambios
            </Button>
          </div>
        </div>
      </SheetContent>
    </Sheet>
  );
}
