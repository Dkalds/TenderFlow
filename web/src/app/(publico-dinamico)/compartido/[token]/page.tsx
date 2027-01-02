import type { ReactNode } from "react";
import type { Metadata } from "next";
import { headers } from "next/headers";
import { notFound } from "next/navigation";
import { BandaPagina, HOJA_BANDA } from "@/app/(publico)/_components/banda-pagina";
import { TITULO_BLOQUE } from "@/app/(publico)/_components/piel-publica";
import type { Schemas } from "@/lib/api-types";
import { cabecerasDeOrigen } from "@/lib/cabeceras-origen";
import { origenApi } from "@/lib/runtime-config";
import { cn, formatCompactCurrency, formatDate, ZONA_ES } from "@/lib/utils";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Dossier de comité compartido · Outvey",
  robots: { index: false, follow: false },
};

type DossierCompartido = Schemas["DossierCompartido"];

async function leerDossier(token: string): Promise<DossierCompartido | null> {
  const base = origenApi();
  if (!base) return null;
  const resp = await fetch(`${base}/api/v1/pursuits/compartido/${encodeURIComponent(token)}`, {
    cache: "no-store",
    redirect: "error",
    headers: { Accept: "application/json", ...cabecerasDeOrigen(await headers()) },
  });
  if (resp.status === 404) return null;
  if (!resp.ok) throw new Error(`Error al cargar el dossier compartido (${resp.status})`);
  return (await resp.json()) as DossierCompartido;
}

const ETIQUETA_VEREDICTO: Record<string, string> = {
  cumple: "Cumple",
  no_cumple: "No cumple",
  desconocido: "Sin verificar",
};

/* Las mismas que `decisionLabel` (`pursuit-presenters`), que no se importa porque
   traería los hooks de la consola a una página pública. */
const ETIQUETA_DECISION: Record<string, string> = {
  pending: "Pendiente",
  go: "GO",
  no_go: "NO-GO",
};

export default async function DossierCompartidoPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const dossier = await leerDossier(token);
  if (!dossier) notFound();

  const importe = dossier.presupuesto_sin_iva_eur ?? dossier.importe_eur;
  const decision = dossier.decision ?? "pending";
  const cifras = [
    ["Presupuesto", importe != null ? formatCompactCurrency(importe) : "Sin publicar"],
    // Se pinta en servidor (UTC): sin la zona, de madrugada salía el día anterior.
    ["Plazo", dossier.fecha_limite ? formatDate(dossier.fecha_limite, "es-ES", ZONA_ES) : "Sin fecha"],
    [
      "Oferta prevista (sin IVA)",
      dossier.offer_price_eur != null ? formatCompactCurrency(dossier.offer_price_eur) : "Sin fijar",
    ],
    ["Decisión", ETIQUETA_DECISION[decision] ?? decision],
  ];

  return (
    <article>
      <BandaPagina titulo={dossier.titulo ?? `Expediente ${dossier.licitacion_id}`}>
        <p className="text-foreground/85 mt-5 flex flex-wrap gap-x-4 gap-y-1 text-base">
          {dossier.organo && <span>{dossier.organo}</span>}
          <span className="font-mono">{dossier.licitacion_id}</span>
          {dossier.lote_numero && <span>Lote {dossier.lote_numero}</span>}
        </p>
        <p className="text-muted-foreground mt-3 flex flex-wrap gap-x-4 gap-y-1 text-sm">
          <span>Dossier de comité (solo lectura)</span>
          {dossier.etiqueta && <span>{dossier.etiqueta}</span>}
          <span>Válido hasta {formatDate(dossier.expires_at, "es-ES", ZONA_ES)}</span>
        </p>
      </BandaPagina>

      <div className="mx-auto w-full max-w-6xl px-4 pb-16 sm:px-6">
        <dl className={cn(HOJA_BANDA, "grid grid-cols-2 gap-x-8 gap-y-6 py-6 sm:py-7 lg:grid-cols-4")}>
          {cifras.map(([rotulo, valor]) => (
            <div key={rotulo}>
              <dt className="text-muted-foreground text-sm">{rotulo}</dt>
              <dd className="font-display tf-tnum mt-1 text-xl leading-tight font-semibold tracking-[-0.02em] sm:text-2xl">
                {valor}
              </dd>
            </div>
          ))}
        </dl>

        <div className="divide-divider divide-y px-2 sm:px-0">
          {dossier.decision_reason && (
            <Seccion titulo="Motivo de la decisión">
              <p className="max-w-[52ch] text-base leading-relaxed whitespace-pre-line">{dossier.decision_reason}</p>
            </Seccion>
          )}

          <Seccion
            titulo="Contraste de solvencia y requisitos"
            nota={`${dossier.checklist_cumple} cumple · ${dossier.checklist_no_cumple} no cumple · ${dossier.checklist_desconocido} sin verificar`}
          >
            <ul className="divide-divider divide-y">
              {(dossier.familias ?? []).map((fam) => (
                <li
                  key={fam.etiqueta}
                  className="flex flex-wrap items-baseline justify-between gap-x-8 gap-y-0.5 py-3 first:pt-0"
                >
                  <span className="text-base font-medium">{fam.etiqueta}</span>
                  <span className="text-base">{ETIQUETA_VEREDICTO[fam.veredicto] ?? fam.veredicto}</span>
                  <span className="text-muted-foreground tf-tnum w-full text-sm">
                    {fam.cumple} cumple · {fam.no_cumple} no cumple · {fam.desconocido} sin verificar
                  </span>
                </li>
              ))}
            </ul>
          </Seccion>

          <SeccionLista titulo="Subrogación de personal (art. 130 LCSP)" textos={dossier.subrogacion ?? []} />
          <SeccionLista titulo="Criterios de adjudicación extraídos del pliego" textos={dossier.criterios ?? []} />
        </div>

        <p className="border-divider text-muted-foreground mx-2 border-t pt-5 text-sm leading-relaxed sm:mx-0">
          Vista compartida de solo lectura. No incluye costes internos de ejecución, márgenes ni comentarios privados.
        </p>
      </div>
    </article>
  );
}

function Seccion({ titulo, nota, children }: { titulo: string; nota?: string; children: ReactNode }) {
  return (
    <section className="grid gap-x-14 gap-y-5 py-10 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
      <div>
        <h2 className={TITULO_BLOQUE}>{titulo}</h2>
        {nota && <p className="text-muted-foreground tf-tnum mt-2 text-sm">{nota}</p>}
      </div>
      <div className="min-w-0">{children}</div>
    </section>
  );
}

function SeccionLista({ titulo, textos }: { titulo: string; textos: string[] }) {
  if (textos.length === 0) return null;
  return (
    <Seccion titulo={titulo}>
      <ul className="list-disc space-y-2 pl-5 text-base leading-relaxed">
        {textos.map((texto) => (
          <li key={texto}>{texto}</li>
        ))}
      </ul>
    </Seccion>
  );
}
