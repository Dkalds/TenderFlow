import type { ReactNode } from "react";
import Link from "next/link";
import type { LicitacionPublica } from "@/lib/publico-api";
import { rutaHubOrgano } from "@/lib/slug";
import { cn, formatCurrency } from "@/lib/utils";
import { fechaOpcional } from "./ficha-formato";
import { ROTULO, TITULO_BLOQUE } from "./piel-publica";
import { plazoPresentacion } from "./plazo";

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
    <Link href={rutaHubOrgano(lic.organo_slug)} className="underline underline-offset-4">
      {lic.organo_contratacion}
    </Link>
  );
}

/**
 * Los tres datos que deciden si el anuncio interesa.
 *
 * Todo son valores del endpoint tal cual — aquí no se calcula ni se interpreta
 * nada (ADR-014). Lo único que se decide es el **rótulo** del plazo: la fecha
 * es la que dio el endpoint y lo que se corrige es la promesa que la envolvía.
 * Un «Fecha límite» sobre un plazo vencido se lee como una convocatoria
 * abierta, y esta ficha es lo primero que ve quien llega desde un buscador.
 *
 * Las etiquetas van en frase y a 11 px (`ROTULO`, decisión D2), no en versal:
 * la versal queda para las cabeceras de columna de tabla. Las cifras de los
 * destacados, en la sans a 20 px con cifras tabulares, como la cifra de un KPI
 * en la consola (D7): el mismo importe se lee igual dentro y fuera. La serif es
 * para titulares, no para datos.
 */
function destacadosDeAnuncio(lic: LicitacionPublica): Par[] {
  const plazo = plazoPresentacion(lic.fecha_limite);
  return [
    ["Presupuesto", lic.importe ? formatCurrency(lic.importe) : null],
    [plazo?.vencido ? "Plazo cerrado" : "Fecha límite", plazo?.fecha ?? null],
    ["Publicación", fechaOpcional(lic.fecha_publicacion)],
  ];
}

/**
 * El resto del anuncio. Lo que ya está arriba (destacados y chips de cabecera:
 * estado y expediente) no se repite aquí.
 */
function datosDeAnuncio(lic: LicitacionPublica): Par[] {
  return [
    ["Órgano de contratación", organo(lic)],
    ["CPV", lic.cpv ?? null],
    ["Tipo de contrato", lic.tipo_contrato ?? null],
    ["Procedimiento", lic.procedimiento ?? null],
    ["Tramitación", lic.tramitacion ?? null],
    ["Inicio de ejecución", fechaOpcional(lic.fecha_inicio)],
    ["Fin de ejecución", fechaOpcional(lic.fecha_fin)],
    ["Duración", lic.duracion_valor ? `${lic.duracion_valor} ${lic.duracion_unidad ?? ""}`.trim() : null],
    ["Provincia", lic.provincia ?? null],
    ["Comunidad autónoma", lic.ccaa ?? null],
  ];
}

/** Sólo se pintan los pares con valor: un campo vacío no ocupa hueco. */
function conValor(pares: Par[]): [string, ReactNode][] {
  return pares.filter((par): par is [string, ReactNode] => Boolean(par[1]));
}

export function DatosDelAnuncio({ lic }: { lic: LicitacionPublica }) {
  const destacados = conValor(destacadosDeAnuncio(lic));
  const datos = conValor(datosDeAnuncio(lic));

  return (
    <>
      {destacados.length > 0 && (
        <dl className="mt-8 grid gap-3 sm:grid-cols-3">
          {destacados.map(([etiqueta, valor]) => (
            <div key={etiqueta} className="border-divider bg-card rounded-xl border p-4">
              <dt className={ROTULO}>{etiqueta}</dt>
              <dd className="text-tf-title tf-tnum mt-1">{valor}</dd>
            </div>
          ))}
        </dl>
      )}

      <h2 className={cn(TITULO_BLOQUE, "mt-12")}>Datos del anuncio</h2>
      <dl className="border-divider bg-card mt-5 grid gap-x-10 gap-y-4 rounded-xl border p-6 sm:grid-cols-2">
        {datos.map(([etiqueta, valor]) => (
          <div key={etiqueta}>
            <dt className={ROTULO}>{etiqueta}</dt>
            <dd className="mt-0.5 text-sm font-medium">{valor}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}
