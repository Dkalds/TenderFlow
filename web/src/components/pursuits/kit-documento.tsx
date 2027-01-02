"use client";

/**
 * Un documento del kit relleno con lo que ya se sabe (CU-46): qué va a faltar,
 * si el pliego trae su propio modelo —que manda sobre este— y la descarga.
 *
 * Se pide al abrirlo y no con el kit: componerlo lee las páginas del pliego.
 */

import * as React from "react";
import Link from "next/link";
import { ChevronDown, Download } from "lucide-react";
import { Aviso, PanelError, ROTULO_DATO } from "@/components/console/panel";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { BotonCita } from "@/components/pliego/tarifas-presupuesto";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useDebounce } from "@/hooks/use-debounce";
import {
  useDescargarDocumentoKit,
  useDocumentoKit,
  type DocumentoKit,
  type HuecoDocumento,
  type TipoPlantilla,
} from "@/hooks/use-documento-kit";
import type { EvidenceRef } from "@/lib/api-types";
import { numeroDeTexto } from "@/lib/forms/valores";
import { cn } from "@/lib/utils";

const LUGARES: ReadonlyArray<{ donde: HuecoDocumento["donde"]; titulo: string }> = [
  { donde: "identidad_fiscal", titulo: "Identidad fiscal de tu organización" },
  { donde: "organizacion", titulo: "Datos de tu organización" },
  { donde: "capacidad", titulo: "Capacidad de tu organización" },
  { donde: "oportunidad", titulo: "En esta oportunidad" },
  { donde: "documento", titulo: "A mano, en el Word" },
];

/** La hoja de Equipo › Empresa donde se rellena cada grupo. */
const PANEL: Partial<Record<HuecoDocumento["donde"], string>> = {
  identidad_fiscal: "nif",
  organizacion: "datos-oferta",
  capacidad: "capacidad",
};

/** El tipo de IVA escrito, o `undefined` si no vale (0–100, dos decimales). */
function ivaDe(texto: string): number | null | undefined {
  if (!texto.trim()) return null;
  const numero = numeroDeTexto(texto);
  const vale = numero != null && numero >= 0 && numero <= 100 && /^\d{1,3}([.,]\d{1,2})?$/.test(texto.trim());
  return vale ? numero : undefined;
}

function ModeloDelPliego({ documento, licitacionId }: { documento: DocumentoKit; licitacionId: string }) {
  const [cita, setCita] = React.useState<EvidenceRef | null>(null);
  const modelos = documento.modelos_pliego ?? [];
  if (modelos.length === 0) {
    return (
      <p className="text-tf-meta text-muted-foreground">
        {documento.modelos_sin_comprobar
          ? "No tenemos el texto del pliego y no sabemos si trae su propio modelo. Compruébalo: si lo trae, usa ese."
          : "No hemos encontrado un modelo propio en el pliego. Compruébalo antes de presentar: si lo trae, usa ese."}
      </p>
    );
  }
  return (
    <Aviso tone="warning" role="note" title="El pliego trae su propio modelo: usa ese">
      <p>Descarga este solo para copiar tus datos.</p>
      <ul className="mt-1 space-y-1">
        {modelos.map(({ titulo, evidencia }) => (
          <li
            key={`${evidencia.documento_id}-${evidencia.start_offset}`}
            className="flex flex-wrap items-center gap-x-2"
          >
            <span>{titulo}</span>
            <BotonCita evidencia={[evidencia]} onVer={setCita} que={titulo} />
          </li>
        ))}
      </ul>
      <PaginaPliegoDialog licitacionId={licitacionId} cita={cita} onClose={() => setCita(null)} />
    </Aviso>
  );
}

function Faltan({ documento }: { documento: DocumentoKit }) {
  const faltan = documento.faltan ?? [];
  const id = React.useId();
  return (
    <section aria-labelledby={id} className="space-y-2">
      <h6 id={id} className={ROTULO_DATO}>
        Qué falta ({faltan.length})
      </h6>
      <p className="text-tf-meta text-muted-foreground">Sale marcado en amarillo como «[Completar: …]».</p>
      <dl className="text-tf-meta space-y-1.5">
        {LUGARES.map(({ donde, titulo }) => {
          const campos = faltan.filter((hueco) => hueco.donde === donde).map((hueco) => hueco.campo);
          if (campos.length === 0) return null;
          const restringida = donde === "identidad_fiscal" && documento.identidad_restringida;
          return (
            <div key={donde}>
              <dt className="font-medium">
                {PANEL[donde] && !restringida ? (
                  <Link href={`/equipo?tab=organizacion#${PANEL[donde]}`} className="text-primary hover:underline">
                    {titulo}
                  </Link>
                ) : (
                  titulo
                )}
              </dt>
              <dd className="text-muted-foreground">
                {campos.join(" · ")}
                {restringida && ". Solo los ve quien administra la organización: pídele que lo descargue."}
              </dd>
            </div>
          );
        })}
      </dl>
    </section>
  );
}

function Detalle({
  pursuitId,
  licitacionId,
  plantilla,
}: {
  pursuitId: number;
  licitacionId: string;
  plantilla: TipoPlantilla;
}) {
  const [ivaTexto, setIvaTexto] = React.useState("");
  const iva = ivaDe(ivaTexto);
  const { data, isPending, error, refetch } = useDocumentoKit(pursuitId, plantilla, useDebounce(iva, 300) ?? null);
  const descargar = useDescargarDocumentoKit(pursuitId, plantilla);
  const idIva = React.useId();

  if (isPending) return <Skeleton className="h-24 w-full" />;
  if (error || !data) {
    return (
      <PanelError
        variant="inline"
        title="No se pudo preparar el documento"
        error={error ?? undefined}
        onRetry={() => void refetch()}
      />
    );
  }
  return (
    <>
      {/* El acceso al expediente se pide después de adjudicar: el pliego no trae modelo. */}
      {plantilla !== "acceso_expediente" && <ModeloDelPliego documento={data} licitacionId={licitacionId} />}
      {plantilla === "oferta_economica" && (
        <Field
          label="Tipo de IVA (%)"
          htmlFor={idIva}
          hint="Compruébalo en el pliego. Vacío, el IVA y el total salen por completar."
          error={iva === undefined ? "Escribe un porcentaje entre 0 y 100, con dos decimales como mucho." : undefined}
          className="max-w-xs"
        >
          <Input
            id={idIva}
            inputMode="decimal"
            className="w-24"
            value={ivaTexto}
            onChange={(event) => setIvaTexto(event.target.value)}
          />
        </Field>
      )}
      <Faltan documento={data} />
      {plantilla === "oferta_economica" && (
        <p className="text-tf-meta text-muted-foreground max-w-prose">
          El precio sale de tu oferta prevista, sin IVA. Si la anotaste con IVA, corrígela antes de descargar.
        </p>
      )}
      <Button
        size="sm"
        variant="outline"
        disabled={descargar.isPending || iva === undefined}
        onClick={() => descargar.mutate(iva ?? null)}
      >
        <Download aria-hidden="true" />
        {descargar.isPending ? "Descargando…" : "Descargar Word"}
      </Button>
    </>
  );
}

export function KitDocumento({
  nombre,
  ...detalle
}: {
  pursuitId: number;
  licitacionId: string;
  plantilla: TipoPlantilla;
  /** Cómo llama el pliego al documento. */
  nombre: string;
}) {
  const [abierto, setAbierto] = React.useState(false);
  const id = React.useId();
  return (
    <div className="mt-1">
      <button
        type="button"
        aria-expanded={abierto}
        aria-controls={id}
        aria-label={`Preparar ${nombre} en Word`}
        onClick={() => setAbierto(!abierto)}
        className="text-tf-meta text-primary inline-flex min-h-6 items-center gap-1 font-medium hover:underline"
      >
        Preparar en Word
        <ChevronDown
          className={cn("h-3 w-3 shrink-0 transition-transform motion-reduce:transition-none", abierto && "rotate-180")}
          aria-hidden="true"
        />
      </button>
      <div id={id} hidden={!abierto} className="mt-2 space-y-3">
        {abierto && <Detalle {...detalle} />}
      </div>
    </div>
  );
}
