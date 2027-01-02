"use client";

/**
 * Campos de una regla en el panel de edición.
 *
 * Comparte los seis campos base con el formulario «Nueva regla» vía
 * `campos-regla-comunes.tsx`, conservando su rejilla de dos columnas (aquél usa
 * tres).
 *
 * `idPrefix` existe porque los dos formularios pueden estar montados a la vez
 * (el Sheet se abre encima de la página) y dos `<label for>` con el mismo `id`
 * dejan al lector de pantalla apuntando al campo equivocado.
 *
 * Los valores y su validación son del formulario que los monta (react-hook-form
 * con el esquema de `WatchlistRuleBody`, S7.2); aquí solo se pintan, junto al
 * error de cada campo enlazado por `aria-describedby` (`Field`).
 *
 * **Los demás criterios viven aquí y no en el alta rápida.** Crear una
 * regla es un gesto de dos campos —qué se busca y poco más— y afinarla es un
 * trabajo aparte que se hace sobre una regla que ya existe y ya tiene un
 * conteo de coincidencias con el que comparar. Meter diez controles en el alta
 * habría convertido el gesto de activación del producto en un formulario.
 */

import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { BANDA_OPTIONS, esDeLaComunidad } from "../_hooks/watchlist-rule-options";
import type { CatalogosCodificados, OpcionCodificada, RuleFormState } from "../_hooks/watchlist-rule-types";
import {
  CampoCcaa,
  CampoCpv,
  CampoFrecuencia,
  CampoImporteMaximo,
  CampoImporteMinimo,
  CampoPalabraClave,
  CampoProvincia,
  CampoSelector,
  CampoTecnologia,
} from "./campos-regla-comunes";

/**
 * Las opciones de una lista CODICE (procedimiento, tipo de contrato): código
 * como valor y etiqueta del catálogo como texto. La regla guarda el código, y
 * el backend casa también con el texto con que lo escribe cada fuente
 * («Serveis», «services»); una palabra del selector antiguo («servicios») no
 * casaba con nada. Si la regla guarda un valor que el catálogo no trae (una
 * regla anterior, o el catálogo aún sin llegar) se ofrece tal cual: un
 * `Select` con un valor sin opción se pinta vacío y parece «Cualquiera».
 */
function opcionesCodificadas(catalogo: OpcionCodificada[], actual: string) {
  const opciones = catalogo.map((o) => ({ value: o.codigo, label: o.etiqueta }));
  if (actual && !opciones.some((o) => o.value === actual)) opciones.push({ value: actual, label: actual });
  return opciones;
}

const SIN_CATALOGOS: CatalogosCodificados = { procedimiento: [], tipo_contrato: [], provincia: [] };

/** Mensaje de error por campo, ya resuelto por el esquema. */
export type RuleFormErrors = Partial<Record<keyof RuleFormState, string>>;

export function RuleFormFields({
  value,
  onChange,
  errores = {},
  ccaaList,
  tecnologiaList = [],
  catalogos = SIN_CATALOGOS,
  idPrefix,
}: {
  value: RuleFormState;
  onChange: (patch: Partial<RuleFormState>) => void;
  errores?: RuleFormErrors;
  ccaaList: string[];
  /** Catálogo de `/meta/filters`; vacío mientras carga o si la API falla. */
  tecnologiaList?: string[];
  /** Catálogos CODICE de `/meta/filters`; vacíos mientras cargan o si la API falla. */
  catalogos?: CatalogosCodificados;
  idPrefix: string;
}) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <CampoPalabraClave
        id={`${idPrefix}-keyword`}
        error={errores.keyword}
        value={value.keyword}
        onChange={(e) => onChange({ keyword: e.target.value })}
      />
      <CampoCpv
        id={`${idPrefix}-cpv`}
        error={errores.cpv}
        value={value.cpv}
        onChange={(e) => onChange({ cpv: e.target.value })}
      />
      <CampoImporteMinimo
        id={`${idPrefix}-importe`}
        error={errores.min_importe}
        value={value.min_importe}
        onChange={(e) => onChange({ min_importe: e.target.value })}
      />
      <CampoImporteMaximo
        id={`${idPrefix}-importe-max`}
        error={errores.max_importe}
        value={value.max_importe}
        onChange={(e) => onChange({ max_importe: e.target.value })}
      />
      <CampoCcaa
        id={`${idPrefix}-ccaa`}
        value={value.ccaa}
        // Una provincia de otra comunidad no casaría con nada: se quita con ella.
        onValueChange={(ccaa) =>
          onChange(esDeLaComunidad(value.provincia, ccaa, catalogos.provincia) ? { ccaa } : { ccaa, provincia: "" })
        }
        ccaaList={ccaaList}
      />
      <CampoProvincia
        id={`${idPrefix}-provincia`}
        value={value.provincia}
        onValueChange={(provincia) => onChange({ provincia })}
        ccaa={value.ccaa}
        provinciaList={catalogos.provincia}
      />

      <CampoTecnologia
        id={`${idPrefix}-tecnologia`}
        value={value.tecnologia}
        onValueChange={(tecnologia) => onChange({ tecnologia })}
        tecnologiaList={tecnologiaList}
      />

      <Field
        label="Órgano de contratación"
        htmlFor={`${idPrefix}-organo`}
        error={errores.organo}
        hint="No hace falta clavar el nombre: se compara sin tildes, sin mayúsculas y sin la forma jurídica."
      >
        <Input
          id={`${idPrefix}-organo`}
          placeholder="p. ej. Ayuntamiento de Alcañiz"
          value={value.organo}
          onChange={(e) => onChange({ organo: e.target.value })}
        />
      </Field>

      <CampoSelector
        label="Procedimiento"
        id={`${idPrefix}-procedimiento`}
        value={value.procedimiento}
        onValueChange={(procedimiento) => onChange({ procedimiento })}
        opciones={opcionesCodificadas(catalogos.procedimiento, value.procedimiento)}
      />

      <CampoSelector
        label="Tipo de contrato"
        id={`${idPrefix}-tipo-contrato`}
        value={value.tipo_contrato}
        onValueChange={(tipo_contrato) => onChange({ tipo_contrato })}
        opciones={opcionesCodificadas(catalogos.tipo_contrato, value.tipo_contrato)}
      />

      <CampoSelector
        label="Banda mínima del Radar"
        id={`${idPrefix}-banda`}
        hint="Con banda, la regla solo mira lo que el Radar puntúa: expedientes abiertos y con el plazo vivo."
        value={value.banda_min}
        // Las opciones salen de `BANDA_OPTIONS`; el esquema rechaza cualquier
        // otra cosa antes de enviar.
        onValueChange={(v) => onChange({ banda_min: v as RuleFormState["banda_min"] })}
        opciones={BANDA_OPTIONS}
      />

      <Field
        label="Plazo mínimo (días)"
        htmlFor={`${idPrefix}-plazo`}
        error={errores.plazo_min_dias}
        hint="Descarta lo que vence antes de que te dé tiempo a preparar la oferta."
      >
        <Input
          id={`${idPrefix}-plazo`}
          type="number"
          min={0}
          max={365}
          placeholder="p. ej. 15"
          value={value.plazo_min_dias}
          onChange={(e) => onChange({ plazo_min_dias: e.target.value })}
        />
      </Field>

      <Field label="Cierra desde" htmlFor={`${idPrefix}-cierre-desde`}>
        <Input
          id={`${idPrefix}-cierre-desde`}
          type="date"
          max={value.cierre_hasta || undefined}
          value={value.cierre_desde}
          onChange={(e) => onChange({ cierre_desde: e.target.value })}
        />
      </Field>
      <Field label="Cierra hasta" htmlFor={`${idPrefix}-cierre-hasta`} error={errores.cierre_hasta}>
        <Input
          id={`${idPrefix}-cierre-hasta`}
          type="date"
          min={value.cierre_desde || undefined}
          value={value.cierre_hasta}
          onChange={(e) => onChange({ cierre_hasta: e.target.value })}
        />
      </Field>

      <Field
        label="Ofertas esperadas, como mucho"
        htmlFor={`${idPrefix}-ofertas`}
        error={errores.max_ofertas_esperadas}
        hint="Las que se esperan por contratos parecidos. Sin contratos con que comparar, o si es un negociado sin publicidad, no avisa."
      >
        <Input
          id={`${idPrefix}-ofertas`}
          type="number"
          min={1}
          max={20}
          placeholder="p. ej. 2"
          value={value.max_ofertas_esperadas}
          onChange={(e) => onChange({ max_ofertas_esperadas: e.target.value })}
        />
      </Field>

      <CampoSelector
        label="Segunda convocatoria"
        id={`${idPrefix}-relanzadas`}
        hint="Las que parecen repetir un concurso desierto o anulado. Así la regla no avisa de contratos que vencen."
        value={value.solo_relanzadas ? "si" : ""}
        onValueChange={(v) => onChange({ solo_relanzadas: v === "si" })}
        sinFiltro="Da igual"
        opciones={[{ value: "si", label: "Solo las que lo parecen" }]}
      />

      <CampoFrecuencia
        id={`${idPrefix}-frequency`}
        value={value.frequency}
        onValueChange={(frequency) => onChange({ frequency })}
      />
    </div>
  );
}
