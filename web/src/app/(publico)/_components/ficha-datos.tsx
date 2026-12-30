import type { ReactNode } from "react";
import Link from "next/link";
import { duracionLegible } from "@/components/ficha/ficha-fechas";
import type { LicitacionPublica } from "@/lib/publico-api";
import { rutaHubOrgano } from "@/lib/slug";
import { fechaOpcional } from "./ficha-formato";
import { TITULO_BLOQUE } from "./piel-publica";

/** Par etiqueta/valor; `null` en el valor significa "la fuente no lo publica". */
type Par = [string, ReactNode | null];

/**
 * El órgano enlaza a su página, que lista todos sus anuncios. El slug lo da el
 * backend con la misma expresión que filtra esa página: calcularlo aquí con
 * `slugificar` divergiría en el plegado y el recorte, y enlazaría a un 404.
 */
function organo(lic: LicitacionPublica): ReactNode | null {
  if (!lic.organo_contratacion) return null;
  if (!lic.organo_slug) return lic.organo_contratacion;
  return (
    <Link
      href={rutaHubOrgano(lic.organo_slug)}
      className="hover:text-primary -my-1.5 inline-block py-1.5 underline underline-offset-4"
    >
      {lic.organo_contratacion}
    </Link>
  );
}

function codigo(cpv: LicitacionPublica["cpv"], nombre: string | null | undefined): ReactNode | null {
  if (!cpv) return null;
  return (
    <>
      <span className="font-mono">{cpv}</span>
      {nombre && ` ${nombre}`}
    </>
  );
}

/**
 * Los datos del anuncio que no están ya arriba (el panel lleva presupuesto,
 * plazo y publicación; la cabecera, fuente, estado y expediente). Valores del
 * endpoint tal cual (ADR-014).
 */
function datosDeAnuncio(lic: LicitacionPublica, cpvNombre: string | null | undefined): Par[] {
  return [
    ["Órgano de contratación", organo(lic)],
    ["CPV", codigo(lic.cpv, cpvNombre)],
    ["Tipo de contrato", lic.tipo_contrato ?? null],
    ["Procedimiento", lic.procedimiento ?? null],
    ["Tramitación", lic.tramitacion ?? null],
    ["Inicio de ejecución", fechaOpcional(lic.fecha_inicio)],
    ["Fin de ejecución", fechaOpcional(lic.fecha_fin)],
    ["Duración", duracionLegible(lic.duracion_valor, lic.duracion_unidad)],
    ["Provincia", lic.provincia ?? null],
    ["Comunidad autónoma", lic.ccaa ?? null],
  ];
}

/** Sólo se pintan los pares con valor: un campo vacío no ocupa hueco. */
export function DatosDelAnuncio({
  lic,
  cpvNombre,
}: {
  lic: LicitacionPublica;
  /** Nombre oficial del CPV, si el índice de hubs lo trae. */
  cpvNombre?: string | null;
}) {
  const datos = datosDeAnuncio(lic, cpvNombre).filter((par): par is [string, ReactNode] => Boolean(par[1]));

  return (
    <section>
      <h2 className={TITULO_BLOQUE}>Datos del anuncio</h2>
      <dl className="divide-divider border-divider mt-5 divide-y border-y">
        {datos.map(([etiqueta, valor]) => (
          <div key={etiqueta} className="grid gap-x-8 gap-y-0.5 py-3 sm:grid-cols-[13rem_minmax(0,1fr)]">
            <dt className="text-muted-foreground text-sm sm:text-base">{etiqueta}</dt>
            <dd className="text-base font-medium">{valor}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
