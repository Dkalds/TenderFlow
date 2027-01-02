"use client";

import { useState } from "react";
import { Aviso, PanelEmpty, PanelError, PanelLoading } from "@/components/console/panel";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { BotonCita } from "@/components/pliego/tarifas-presupuesto";
import { Button } from "@/components/ui/button";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { useControlOferta, useRevisarDocumento } from "@/hooks/use-pursuit-kit";
import type { Pursuit } from "@/hooks/use-pursuits";
import type { EvidenceRef, Schemas } from "@/lib/api-types";
import { cn, formatDateTime } from "@/lib/utils";
import { FilaPlegable } from "./fila-plegable";
import { CASILLA, ETIQUETA, ListaRevision, SELECTOR } from "./revision-documentos";

type Revision = Schemas["RevisionDocumento"];
type Hallazgo = Schemas["HallazgoDocumento"];
type Criterio = Schemas["CriterioDocumento"];
type Sobre = Revision["sobre"];
type VerCita = (cita: EvidenceRef) => void;

const SOBRE: Record<Sobre, string> = {
  juicio_valor: "Juicio de valor (memoria técnica)",
  formulas: "Precio o fórmulas",
};

/** De más a menos grave, que es como los manda la API. */
const GRAVEDAD: ReadonlyArray<{ clave: Hallazgo["gravedad"]; titulo: string; tono?: string }> = [
  { clave: "exclusion", titulo: "Puede dejarte fuera", tono: "text-destructive" },
  { clave: "puntos", titulo: "Puede costarte puntos", tono: "text-warning" },
  { clave: "revisar", titulo: "Compruébalo" },
  { clave: "dato", titulo: "Lo que hemos contrastado" },
];

const enPagina = (pagina: number | null | undefined) => (pagina == null ? "" : ` · página ${pagina}`);

function Citas({ hallazgo, onVer }: { hallazgo: Hallazgo; onVer: VerCita }) {
  const { citas = [], pliego = [], mas } = hallazgo;
  if (!citas.length && !pliego.length) return null;
  return (
    <ul className="text-muted-foreground text-tf-meta mt-1 space-y-1">
      {citas.map((cita, i) => (
        <li key={i} className="wrap-anywhere">
          Tu documento{enPagina(cita.pagina)}: «{cita.cita}»
        </li>
      ))}
      {mas > 0 && <li>{mas === 1 ? "Y en otra página más." : `Y en otras ${mas} páginas.`}</li>}
      {pliego.map((cita, i) => (
        <li key={`pliego-${i}`} className="wrap-anywhere">
          Pliego · <BotonCita evidencia={[cita]} onVer={onVer} que={hallazgo.titulo} />
          {cita.ocr && " (escaneado)"}: «{cita.quote.trim()}»
        </li>
      ))}
    </ul>
  );
}

function estadoDe({ estado, cita, con_ia }: Criterio) {
  if (estado === "no_encontrado") return "No lo encontramos";
  const donde = cita?.pagina == null ? "" : ` en la página ${cita.pagina}`;
  return `${estado === "tratado" ? "Lo tratas" : "Lo mencionas"}${donde}${con_ia ? ", según la IA" : ""}`;
}

function Resultado({ revision, onVer }: { revision: Revision; onVer: VerCita }) {
  const { hallazgos = [], criterios = [], sin_mirar = [] } = revision;
  return (
    <div className="space-y-4">
      {revision.revisar && (
        <Aviso tone="warning" title="Revísalo otra vez">
          Desde esta revisión ha cambiado el precio, el lote, el pliego o sus criterios.
        </Aviso>
      )}
      <p className="text-muted-foreground text-tf-meta">
        Revisado el {formatDateTime(revision.creada_at)} como sobre de {SOBRE[revision.sobre].toLowerCase()}
        {revision.paginas == null ? "." : ` · ${revision.paginas} ${revision.paginas === 1 ? "página" : "páginas"}.`}
      </p>
      {hallazgos.every(({ gravedad }) => gravedad === "dato") && (
        <p className="font-medium">No encontramos nada en lo que miramos. Eso no significa que la oferta esté bien.</p>
      )}
      {GRAVEDAD.map(({ clave, titulo, tono }) => {
        const suyos = hallazgos.filter(({ gravedad }) => gravedad === clave);
        if (suyos.length === 0) return null;
        return (
          <div key={clave}>
            <h4 className={cn("font-semibold", tono)}>{titulo}</h4>
            <ul className="divide-divider-subtle divide-y">
              {suyos.map((hallazgo) => (
                <li key={`${hallazgo.comprobacion}-${hallazgo.titulo}`} className="py-2">
                  <p className="font-medium wrap-anywhere">{hallazgo.titulo}</p>
                  <p>{hallazgo.detalle}</p>
                  <Citas hallazgo={hallazgo} onVer={onVer} />
                </li>
              ))}
            </ul>
          </div>
        );
      })}
      {criterios.length > 0 && (
        <div>
          <h4 className="font-semibold">Criterios de juicio de valor</h4>
          <ul className="divide-divider-subtle divide-y">
            {criterios.map((criterio, i) => (
              <li key={`${i}-${criterio.nombre}`} className="text-muted-foreground text-tf-meta py-2">
                <div className="flex flex-wrap justify-between gap-x-4">
                  <span className="text-foreground text-tf-body min-w-0 wrap-anywhere">{criterio.nombre}</span>
                  <span className={cn(criterio.estado === "no_encontrado" && "text-warning font-medium")}>
                    {estadoDe(criterio)}
                  </span>
                </div>
                {criterio.cita && <p className="wrap-anywhere">«{criterio.cita.cita}»</p>}
                {criterio.pliego && (
                  <p>
                    Pliego · <BotonCita evidencia={[criterio.pliego]} onVer={onVer} que={criterio.nombre} />
                  </p>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      <ListaRevision titulo="Lo que no hemos podido mirar" items={sin_mirar} />
    </div>
  );
}

function Detalle({ pursuit }: { pursuit: Pursuit }) {
  const puedeEscribir = usePuedeEscribir();
  const { consulta } = useControlOferta(pursuit.id);
  const revisar = useRevisarDocumento(pursuit.id);
  const [elegido, setElegido] = useState<number>();
  const [sobreElegido, setSobre] = useState<Sobre>();
  const [conIa, setConIa] = useState(false);
  const [cita, setCita] = useState<EvidenceRef | null>(null);

  const control = consulta.data;
  if (!control) {
    return consulta.error ? (
      <PanelError
        variant="inline"
        title="No se pudieron cargar los documentos"
        error={consulta.error}
        onRetry={() => void consulta.refetch()}
      />
    ) : (
      <PanelLoading height={140} />
    );
  }
  const { adjuntos } = control;
  // Sin elegir, el último que se revisó; si no hay ninguno, el primero.
  const adjunto =
    adjuntos.find(({ id }) => id === elegido) ??
    adjuntos
      .filter(({ documento }) => documento)
      .toSorted((a, b) => b.documento!.creada_at.localeCompare(a.documento!.creada_at))[0] ??
    adjuntos[0];
  if (!adjunto) {
    return (
      <PanelEmpty size="linea" title="No hay documentos que revisar." hint="Sube la memoria técnica en Adjuntos." />
    );
  }
  const revision = adjunto.documento;
  const pendiente = revision?.estado === "pendiente";
  const sobre = sobreElegido ?? revision?.sobre ?? "juicio_valor";
  const ofreceIa = control.ia_documentos && sobre === "juicio_valor";
  return (
    <div className="text-tf-body max-w-[75ch] space-y-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <label className={ETIQUETA}>
          Documento
          <select
            className={SELECTOR}
            value={adjunto.id}
            onChange={(evento) => {
              setElegido(Number(evento.target.value));
              setSobre(undefined);
            }}
          >
            {adjuntos.map(({ id, nombre }) => (
              <option key={id} value={id}>
                {nombre}
              </option>
            ))}
          </select>
        </label>
        {puedeEscribir && (
          <label className={ETIQUETA}>
            Sobre en el que va
            <select
              className={SELECTOR}
              value={sobre}
              disabled={pendiente}
              onChange={(evento) => setSobre(evento.target.value as Sobre)}
            >
              {Object.entries(SOBRE).map(([clave, nombre]) => (
                <option key={clave} value={clave}>
                  {nombre}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {puedeEscribir && (
        <>
          {ofreceIa && (
            <label className="flex items-start gap-2">
              <input
                type="checkbox"
                aria-label="Buscar con IA los criterios que no aparezcan. El texto del documento se manda al proveedor de IA."
                className={cn(CASILLA, "mt-0.5")}
                checked={conIa}
                disabled={pendiente}
                onChange={(evento) => setConIa(evento.target.checked)}
              />
              Buscar con IA los criterios que no aparezcan. El texto del documento se manda al proveedor de IA.
            </label>
          )}
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={pendiente || revisar.isPending}
            onClick={() => revisar.mutate({ attachmentId: adjunto.id, sobre, con_ia: ofreceIa && conIa })}
          >
            {revision?.estado === "hecha" ? "Revisar otra vez" : "Revisar documento"}
          </Button>
        </>
      )}
      {/* Siempre montada: así se oye el cambio de «revisando» a «revisado». */}
      <p role="status" className={cn("font-medium", !pendiente && "sr-only")}>
        {pendiente ? "Revisando el documento…" : revision?.estado === "hecha" ? "Documento revisado" : ""}
      </p>
      {!revision && (
        <p className="text-muted-foreground text-tf-meta">
          Busca tu precio y otros datos del sobre de fórmulas, compara la extensión con la que pide el pliego y mira si
          respondes a cada criterio.
        </p>
      )}
      {revision?.estado === "error" && (
        <PanelError variant="inline" title="No se pudo revisar" message={revision.error} />
      )}
      {revision?.estado === "hecha" && <Resultado revision={revision} onVer={setCita} />}
      <PaginaPliegoDialog licitacionId={pursuit.licitacion_id} cita={cita} onClose={() => setCita(null)} />
    </div>
  );
}

/** Lo que puede dejar fuera la oferta, o costarle puntos, leyendo el documento que se va a entregar. */
export function RevisarDocumento({
  pursuit,
  abierta,
  onAlternar,
}: {
  pursuit: Pursuit;
  abierta: boolean;
  onAlternar: (abierta: boolean) => void;
}) {
  return (
    <FilaPlegable
      titulo="Revisar documento"
      pista="Precio a la vista, extensión y criterios sin responder"
      abierta={abierta}
      onAlternar={onAlternar}
    >
      <Detalle key={pursuit.id} pursuit={pursuit} />
    </FilaPlegable>
  );
}
