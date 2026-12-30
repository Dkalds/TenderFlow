import type { Metadata } from "next";
import { notFound } from "next/navigation";
import type { Schemas } from "@/lib/api-types";
import { origenApi } from "@/lib/runtime-config";
import { formatCompactCurrency, formatDate } from "@/lib/utils";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Dossier de comité compartido · TenderFlow",
  robots: { index: false, follow: false },
};

type DossierCompartido = Schemas["DossierCompartido"];

async function leerDossier(token: string): Promise<DossierCompartido | null> {
  const base = origenApi();
  if (!base) return null;
  const resp = await fetch(`${base}/api/v1/pursuits/compartido/${encodeURIComponent(token)}`, {
    cache: "no-store",
    headers: { Accept: "application/json" },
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

export default async function DossierCompartidoPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const dossier = await leerDossier(token);
  if (!dossier) notFound();

  const importe = dossier.presupuesto_sin_iva_eur ?? dossier.importe_eur;

  return (
    <main className="mx-auto max-w-4xl space-y-8 px-5 py-10">
      <header className="space-y-2">
        <p className="text-tf-meta text-muted-foreground">
          {["Dossier de comité (solo lectura)", dossier.etiqueta, `Válido hasta ${formatDate(dossier.expires_at)}`]
            .filter(Boolean)
            .join(" · ")}
        </p>
        <h1 className="font-display text-tf-headline text-balance">
          {dossier.titulo ?? `Expediente ${dossier.licitacion_id}`}
        </h1>
        <p className="text-tf-body text-muted-foreground">
          {[dossier.organo, dossier.licitacion_id, dossier.lote_numero && `Lote ${dossier.lote_numero}`]
            .filter(Boolean)
            .join(" · ")}
        </p>
      </header>

      <dl className="border-divider grid grid-cols-2 gap-6 border-y py-5 sm:grid-cols-4">
        <div>
          <dt className="text-tf-micro text-muted-foreground uppercase">Presupuesto</dt>
          <dd className="tf-tnum text-tf-kpi mt-1">
            {importe != null ? formatCompactCurrency(importe) : "Sin publicar"}
          </dd>
        </div>
        <div>
          <dt className="text-tf-micro text-muted-foreground uppercase">Plazo</dt>
          <dd className="tf-tnum text-tf-kpi mt-1">
            {dossier.fecha_limite ? formatDate(dossier.fecha_limite) : "Sin fecha"}
          </dd>
        </div>
        <div>
          <dt className="text-tf-micro text-muted-foreground uppercase">Oferta prevista (sin IVA)</dt>
          <dd className="tf-tnum text-tf-kpi mt-1">
            {dossier.offer_price_eur != null ? formatCompactCurrency(dossier.offer_price_eur) : "Sin fijar"}
          </dd>
        </div>
        <div>
          <dt className="text-tf-micro text-muted-foreground uppercase">Decisión</dt>
          <dd className="text-tf-kpi mt-1 uppercase">{dossier.decision ?? "Pendiente"}</dd>
        </div>
      </dl>

      {dossier.decision_reason && (
        <section className="space-y-1">
          <h2 className="text-tf-title">Motivo de la decisión</h2>
          <p className="text-tf-body text-muted-foreground">{dossier.decision_reason}</p>
        </section>
      )}

      <section className="space-y-3">
        <h2 className="text-tf-title">
          Contraste de solvencia y requisitos ({dossier.checklist_cumple} cumple · {dossier.checklist_no_cumple} no
          cumple · {dossier.checklist_desconocido} sin verificar)
        </h2>
        <div className="grid gap-3 sm:grid-cols-2">
          {(dossier.familias ?? []).map((fam) => (
            <div key={fam.etiqueta} className="border-divider bg-card rounded-md border p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-tf-body font-medium">{fam.etiqueta}</span>
                <span className="text-tf-meta text-muted-foreground">
                  {ETIQUETA_VEREDICTO[fam.veredicto] ?? fam.veredicto}
                </span>
              </div>
              <p className="text-tf-micro text-muted-foreground mt-1">
                {fam.cumple} cumple · {fam.no_cumple} no cumple · {fam.desconocido} sin verificar
              </p>
            </div>
          ))}
        </div>
      </section>

      {(dossier.subrogacion ?? []).length > 0 && (
        <section className="space-y-2">
          <h2 className="text-tf-title">Subrogación de personal (art. 130 LCSP)</h2>
          <ul className="text-tf-body list-disc space-y-1 pl-5">
            {(dossier.subrogacion ?? []).map((texto) => (
              <li key={texto}>{texto}</li>
            ))}
          </ul>
        </section>
      )}

      {(dossier.criterios ?? []).length > 0 && (
        <section className="space-y-2">
          <h2 className="text-tf-title">Criterios de adjudicación extraídos del pliego</h2>
          <ul className="text-tf-body list-disc space-y-1 pl-5">
            {(dossier.criterios ?? []).map((texto) => (
              <li key={texto}>{texto}</li>
            ))}
          </ul>
        </section>
      )}

      <footer className="border-divider text-tf-micro text-muted-foreground border-t pt-4">
        Vista compartida de solo lectura. No incluye costes internos de ejecución, márgenes ni comentarios privados.
      </footer>
    </main>
  );
}
