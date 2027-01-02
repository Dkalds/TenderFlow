import type * as React from "react";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, formatCurrency } from "@/lib/utils";
import { BANDA_OPTIONS, ccaaLabel, textoCierre, textoOfertas } from "../_hooks/watchlist-rule-options";
import type { ApiRule, CatalogosCodificados, OpcionCodificada } from "../_hooks/watchlist-rule-types";

/**
 * Un criterio de la regla, en su chapa. `obvio`: el valor se entiende solo («Madrid»,
 * «Contrato menor») y el rótulo queda para el lector de pantalla.
 */
function Criterio({ label, obvio, children }: { label: string; obvio?: boolean; children: React.ReactNode }) {
  return (
    <div className="bg-secondary text-tf-meta flex min-h-6 max-w-full min-w-0 items-center gap-1.5 rounded-md px-2 py-0.5">
      <dt className={obvio ? "sr-only" : "text-muted-foreground flex-none"}>{label}</dt>
      <dd className="min-w-0 font-medium break-words">{children}</dd>
    </div>
  );
}

/** La etiqueta de un código CODICE; el código, si el catálogo no lo trae. */
function etiquetaDe(catalogo: OpcionCodificada[] | undefined, codigo: string): string {
  return catalogo?.find((o) => o.codigo === codigo)?.etiqueta ?? codigo;
}

/** El valor único de un criterio y los de su lista, que en una regla son lo uno o lo otro. */
const valoresDe = (uno: string | null | undefined, varios: string[] | undefined) => [
  ...new Set([...(uno ? [uno] : []), ...(varios ?? [])]),
];

/** Todos los criterios de una regla, guardada o recién entendida de una frase. */
export function CriteriosDeRegla({
  rule,
  catalogos,
  className,
}: {
  rule: Partial<ApiRule>;
  /** Catálogos CODICE de `/meta/filters`, para leer el procedimiento y el tipo de contrato. */
  catalogos?: CatalogosCodificados;
  className?: string;
}) {
  const cierre = textoCierre(rule.cierre_desde, rule.cierre_hasta);
  const tecnologias = valoresDe(rule.tecnologia, rule.tecnologias);
  const cpvs = valoresDe(rule.cpv, rule.cpvs);
  const ccaas = valoresDe(rule.ccaa, rule.ccaas);
  const provincias = valoresDe(rule.provincia, rule.provincias);
  return (
    <dl className={cn("flex flex-wrap gap-1.5", className)}>
      {rule.keyword && <Criterio label="Palabra clave">{rule.keyword}</Criterio>}
      {tecnologias.length > 0 && (
        <Criterio label="Tecnología">{tecnologias.map((codigo) => nombreTecnologia(codigo)).join(" o ")}</Criterio>
      )}
      {rule.organo && (
        <Criterio obvio label="Órgano">
          {rule.organo}
        </Criterio>
      )}
      {cpvs.length > 0 && (
        <Criterio label="CPV">
          <span className="font-mono">{cpvs.join(" o ")}</span>
        </Criterio>
      )}
      {rule.min_importe != null && (
        <Criterio label="Desde">
          <span className="tf-tnum">{formatCurrency(rule.min_importe)}</span>
        </Criterio>
      )}
      {rule.max_importe != null && (
        <Criterio label="Hasta">
          <span className="tf-tnum">{formatCurrency(rule.max_importe)}</span>
        </Criterio>
      )}
      {ccaas.length > 0 && (
        <Criterio obvio label="Comunidad">
          {ccaas.map(ccaaLabel).join(" o ")}
        </Criterio>
      )}
      {provincias.length > 0 && <Criterio label="Provincia">{provincias.join(" o ")}</Criterio>}
      {rule.procedimiento && (
        <Criterio obvio label="Procedimiento">
          {etiquetaDe(catalogos?.procedimiento, rule.procedimiento)}
        </Criterio>
      )}
      {rule.tipo_contrato && (
        <Criterio obvio label="Contrato">
          {etiquetaDe(catalogos?.tipo_contrato, rule.tipo_contrato)}
        </Criterio>
      )}
      {rule.banda_min && (
        <Criterio label={rule.visibility === "organization" ? "Banda corporativa" : "Banda de tu Radar"}>
          {BANDA_OPTIONS.find((o) => o.value === rule.banda_min)?.label ?? rule.banda_min}
        </Criterio>
      )}
      {rule.plazo_min_dias != null && (
        // Cero es lo que guarda «en plazo»: con fecha límite y sin vencer.
        <Criterio obvio={rule.plazo_min_dias === 0} label="Plazo mínimo">
          {rule.plazo_min_dias === 0 ? "En plazo" : <span className="tf-tnum">{rule.plazo_min_dias} días</span>}
        </Criterio>
      )}
      {cierre && (
        <Criterio label="Cierre">
          <span className="tf-tnum">{cierre}</span>
        </Criterio>
      )}
      {rule.max_ofertas_esperadas != null && (
        <Criterio obvio label="Competencia">
          {textoOfertas(rule.max_ofertas_esperadas)}
        </Criterio>
      )}
      {rule.solo_relanzadas && (
        <Criterio obvio label="Segunda convocatoria">
          Solo las que parece que vuelven a salir
        </Criterio>
      )}
    </dl>
  );
}
