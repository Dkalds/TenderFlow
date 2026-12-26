"use client";

/**
 * Formulario de alta de una regla de seguimiento.
 *
 * Plegable con su cabecera: la pantalla la usa a diario quien ya tiene sus
 * reglas puestas, y el formulario abierto empujaba el listado fuera de la
 * primera pantalla. La cabecera es un `<button aria-expanded>` de verdad, con
 * el chevron a la derecha (el de un desplegable, no un adorno del título).
 *
 * Comparte los cinco campos base con el panel de edición
 * (`campos-regla-comunes.tsx`), pero conserva su propia rejilla de tres
 * columnas con el botón de alta como sexta celda. Ver la nota de
 * `rule-form-fields.tsx`.
 *
 * Los valores y la validación son de react-hook-form con el esquema de alta
 * rápida (S7.2): cada error sale debajo de su campo, enlazado a él (`Field`).
 *
 * Lo que el prefill trae sin campo aquí (tecnología, órgano, procedimiento) se
 * enseña debajo, con «Quitar»: se guarda con la regla, y un filtro que no se
 * ve es una alerta que calla sin explicación.
 */

import * as React from "react";
import { ChevronDown, Plus } from "lucide-react";
import { Controller, useWatch } from "react-hook-form";
import { Panel } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn } from "@/lib/utils";
import type { NuevaReglaForm } from "../_hooks/use-mi-watchlist";
import type { CatalogosCodificados, OpcionCodificada } from "../_hooks/watchlist-rule-types";
import { type CriteriosDelPrefill, hayCriteriosDelPrefill } from "../_hooks/use-preview-regla";
import {
  CampoCcaa,
  CampoCpv,
  CampoFrecuencia,
  CampoImporteMinimo,
  CampoPalabraClave,
} from "./campos-regla-comunes";
import { VistaPreviaRuido } from "./vista-previa-ruido";

/** «Además filtra por…»: los criterios del prefill, con su etiqueta legible. */
function CriteriosDelPrefillNota({
  criterios,
  procedimientoList,
  onQuitar,
}: {
  criterios: CriteriosDelPrefill;
  procedimientoList: OpcionCodificada[];
  onQuitar: () => void;
}) {
  if (!hayCriteriosDelPrefill(criterios)) return null;
  const { tecnologia, organo, procedimiento, plazo_min_dias: margen } = criterios;
  const etiqueta = procedimientoList.find((o) => o.codigo === procedimiento)?.etiqueta ?? procedimiento;
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2 text-tf-meta">
      <span className="text-muted-foreground">Además filtra por</span>
      {tecnologia && <Badge size="sm" variant="outline">Tecnología: {nombreTecnologia(tecnologia)}</Badge>}
      {organo.trim() && <Badge size="sm" variant="outline">Órgano: {organo.trim()}</Badge>}
      {procedimiento && <Badge size="sm" variant="outline">Procedimiento: {etiqueta}</Badge>}
      {margen && (
        <Badge size="sm" variant="outline">
          {margen === "0" ? "En plazo" : `Plazo mínimo: ${margen} días`}
        </Badge>
      )}
      <Button type="button" variant="link" size="sm" className="h-auto px-0" onClick={onQuitar}>
        Quitar
      </Button>
    </div>
  );
}

export function NuevaReglaCard({
  form,
  ccaaList,
  catalogos,
  open,
  onToggle,
}: {
  form: NuevaReglaForm;
  ccaaList: string[];
  catalogos: CatalogosCodificados;
  open: boolean;
  onToggle: () => void;
}) {
  const { control, register, formState } = form.form;
  const errores = formState.errors;
  const keyword = useWatch({ control, name: "keyword" });
  const cuerpoId = React.useId();

  return (
    <Panel className="p-0">
      <h2>
        <button
          type="button"
          aria-expanded={open}
          // Solo con el cuerpo montado: plegado no existe el id al que apuntar.
          aria-controls={open ? cuerpoId : undefined}
          onClick={onToggle}
          className="tf-pressable flex w-full items-center gap-2 rounded-xl px-4 py-3 text-left text-tf-body font-semibold"
        >
          Nueva regla de seguimiento
          <ChevronDown
            aria-hidden="true"
            // `rotate-*` escribe `rotate`, no `transform`: la transición nombra esa.
            className={cn(
              "ml-auto h-4 w-4 flex-none text-muted-foreground transition-[rotate]",
              !open && "-rotate-90",
            )}
          />
        </button>
      </h2>
      {open && (
        <div id={cuerpoId} className="border-t border-divider px-4 pb-4 pt-3.5">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <CampoPalabraClave
              id="wl-keyword"
              obligatorio
              error={errores.keyword?.message}
              {...register("keyword")}
              onKeyDown={(e) => e.key === "Enter" && form.submit()}
            />
            <CampoCpv id="wl-cpv" error={errores.cpv?.message} {...register("cpv")} />
            <CampoImporteMinimo id="wl-importe" error={errores.min_importe?.message} {...register("min_importe")} />
            <Controller
              control={control}
              name="ccaa"
              render={({ field }) => (
                <CampoCcaa
                  id="wl-ccaa"
                  value={field.value}
                  onValueChange={field.onChange}
                  ccaaList={ccaaList}
                />
              )}
            />
            <Controller
              control={control}
              name="frequency"
              render={({ field }) => (
                <CampoFrecuencia
                  id="wl-frequency"
                  value={field.value}
                  onValueChange={field.onChange}
                />
              )}
            />
            <div className="flex items-end">
              <Button onClick={form.submit} disabled={!keyword.trim() || form.creating} className="w-full">
                <Plus aria-hidden="true" />
                Añadir regla
              </Button>
            </div>
          </div>
          <CriteriosDelPrefillNota
            criterios={form.criteriosDelPrefill}
            procedimientoList={catalogos.procedimiento}
            onQuitar={form.quitarCriteriosDelPrefill}
          />
          {/* F5.5 — antes de crearla, cuántas alertas habría dado cada semana. */}
          <div className="mt-4 space-y-2">
            <div className="flex flex-wrap items-center gap-3">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={form.probar}
                disabled={!keyword.trim() || form.preview.isPending}
              >
                Ver cuántas alertas daría
              </Button>
              {form.preview.isPending && <span className="text-tf-meta text-muted-foreground">Calculando…</span>}
              {form.preview.isError && (
                <span className="text-tf-meta text-destructive">No se pudo calcular la vista previa.</span>
              )}
            </div>
            {form.preview.isSuccess && <VistaPreviaRuido preview={form.preview.data} />}
          </div>
        </div>
      )}
    </Panel>
  );
}
