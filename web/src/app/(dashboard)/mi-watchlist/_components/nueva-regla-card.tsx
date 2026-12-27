"use client";

/**
 * Formulario de alta de una regla de seguimiento.
 *
 * Plegable con su cabecera: la pantalla la usa a diario quien ya tiene sus
 * reglas puestas, y el formulario abierto empujaba el listado fuera de la
 * primera pantalla. La cabecera es un `<button aria-expanded>` de verdad, con
 * el chevron a la derecha (el de un desplegable, no un adorno del título).
 *
 * Comparte los seis campos base con el panel de edición
 * (`campos-regla-comunes.tsx`), pero conserva su propia rejilla de tres
 * columnas. Ver la nota de `rule-form-fields.tsx`.
 *
 * Los valores y la validación son de react-hook-form con el esquema de alta
 * rápida (S7.2): cada error sale debajo de su campo, enlazado a él (`Field`).
 * Ningún campo es obligatorio; hace falta un criterio, el que sea.
 *
 * Lo que el prefill trae sin campo aquí (`CriteriosDelPrefill`) se enseña
 * debajo, con «Quitar»: se guarda con la regla, y un filtro que no se ve es una
 * alerta que calla sin explicación.
 */

import * as React from "react";
import { ChevronDown, Plus } from "lucide-react";
import { Controller, useWatch } from "react-hook-form";
import { Panel } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { importeDeTexto } from "@/lib/forms/valores";
import { cn, formatCurrency } from "@/lib/utils";
import type { NuevaReglaForm, NuevaReglaValores } from "../_hooks/use-mi-watchlist";
import type { CatalogosCodificados, OpcionCodificada } from "../_hooks/watchlist-rule-types";
import { type CriteriosDelPrefill, hayCriteriosDelPrefill, reglaDelAlta } from "../_hooks/use-preview-regla";
import { tieneCriterio } from "../_hooks/use-watchlist-rules";
import { textoCierre } from "../_hooks/watchlist-rule-options";
import {
  CampoCcaa,
  CampoCpv,
  CampoFrecuencia,
  CampoImporteMinimo,
  CampoPalabraClave,
  CampoTecnologia,
} from "./campos-regla-comunes";
import { VistaPreviaRuido } from "./vista-previa-ruido";

const sinSuscripcion = () => () => {};

/** «Además filtra por…»: los criterios del prefill, con su etiqueta legible. */
function CriteriosDelPrefillNota({
  criterios,
  catalogos,
  onQuitar,
}: {
  criterios: CriteriosDelPrefill;
  catalogos: CatalogosCodificados;
  onQuitar: () => void;
}) {
  if (!hayCriteriosDelPrefill(criterios)) return null;
  const { organo, procedimiento, tipo_contrato: tipo, plazo_min_dias: margen, provincia } = criterios;
  const etiquetaDe = (opciones: OpcionCodificada[], codigo: string) =>
    opciones.find((o) => o.codigo === codigo)?.etiqueta ?? codigo;
  const importeMaximo = importeDeTexto(criterios.max_importe);
  const cierre = textoCierre(criterios.cierre_desde, criterios.cierre_hasta);
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2 text-tf-meta">
      <span className="text-muted-foreground">Además filtra por</span>
      {provincia && <Badge size="sm" variant="outline">Provincia: {provincia}</Badge>}
      {importeMaximo != null && <Badge size="sm" variant="outline">Hasta {formatCurrency(importeMaximo)}</Badge>}
      {cierre && <Badge size="sm" variant="outline">Cierran {cierre}</Badge>}
      {organo.trim() && <Badge size="sm" variant="outline">Órgano: {organo.trim()}</Badge>}
      {procedimiento && (
        <Badge size="sm" variant="outline">Procedimiento: {etiquetaDe(catalogos.procedimiento, procedimiento)}</Badge>
      )}
      {tipo && <Badge size="sm" variant="outline">Contrato: {etiquetaDe(catalogos.tipo_contrato, tipo)}</Badge>}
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
  tecnologiaList,
  catalogos,
  open,
  onToggle,
}: {
  form: NuevaReglaForm;
  ccaaList: string[];
  tecnologiaList: string[];
  catalogos: CatalogosCodificados;
  open: boolean;
  onToggle: () => void;
}) {
  const { control, register, formState } = form.form;
  const errores = formState.errors;
  // `defaultValues` trae las seis claves: lo observado está completo aunque el
  // tipo de `useWatch` lo declare parcial.
  const valores = useWatch({ control }) as NuevaReglaValores;
  const sinCriterio = !tieneCriterio(reglaDelAlta(valores, form.criteriosDelPrefill));
  const cuerpoId = React.useId();
  // El HTML del servidor trae «Añadir regla» desactivado (no sabe la organización)
  // y React no corrige atributos al hidratar: con todo ya en caché se quedaba así.
  const hidratado = React.useSyncExternalStore(sinSuscripcion, () => true, () => false);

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
              error={errores.keyword?.message}
              {...register("keyword")}
              onKeyDown={(e) => e.key === "Enter" && form.submit()}
            />
            <Controller
              control={control}
              name="tecnologia"
              render={({ field }) => (
                <CampoTecnologia
                  id="wl-tecnologia"
                  value={field.value}
                  onValueChange={field.onChange}
                  tecnologiaList={tecnologiaList}
                />
              )}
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
          </div>
          <CriteriosDelPrefillNota
            criterios={form.criteriosDelPrefill}
            catalogos={catalogos}
            onQuitar={form.quitarCriteriosDelPrefill}
          />
          {form.provinciaSinGuardar && (
            <p className="mt-3 text-tf-meta text-muted-foreground">
              Provincia «{form.provinciaSinGuardar}»: una regla no puede guardarla. Elige la comunidad o crea una regla
              por provincia.
            </p>
          )}
          <p className="mt-3 max-w-[78ch] text-pretty text-tf-meta text-muted-foreground">
            Te avisa de las licitaciones nuevas que casan y, con hasta 12 meses de margen, de los contratos de ese
            segmento que vencen y de quién los tiene.
          </p>
          <div className="mt-4 space-y-2">
            <div className="flex flex-wrap items-center gap-3">
              <Button
                type="button"
                size="sm"
                onClick={form.submit}
                disabled={sinCriterio || form.creating || !hidratado}
              >
                <Plus aria-hidden="true" />
                Añadir regla
              </Button>
              {/* F5.5 — antes de crearla, cuántas alertas habría dado cada semana. */}
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={form.probar}
                disabled={sinCriterio || form.preview.isPending}
              >
                Ver cuántas alertas daría
              </Button>
              {sinCriterio && (
                <span className="text-tf-meta text-muted-foreground">Rellena al menos un criterio.</span>
              )}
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
