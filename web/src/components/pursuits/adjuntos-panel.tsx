"use client";

/**
 * Adjuntos del equipo en la ficha de la oportunidad (C6.3, CU-27).
 *
 * La pestaña Expediente enseña los documentos del pliego; aquí van los que el
 * equipo escribe para responderlo: la propuesta, los anexos, el presupuesto. El
 * backend tenía subida, listado, descarga firmada y retirada desde C6.3, y la
 * consola no tenía ninguna pantalla que los usara.
 *
 * Tres cosas las dicta el servidor y aquí solo se leen:
 *
 * - **Si el entorno acepta adjuntos.** Sin almacén de objetos (ADR-029) la
 *   subida respondería 503 después de enviar el fichero; la política lo dice
 *   antes, y la pantalla lo cuenta en vez de ofrecer un botón que siempre falla.
 * - **El tope y los tipos.** Vienen de `GET /pursuits/adjuntos/politica`, las
 *   mismas constantes con las que el servidor valida; avisar antes solo ahorra
 *   subir 25 MB para oír que no.
 * - **Quién escribe.** Un `viewer` ve y descarga, pero no sube ni retira: el
 *   botón no aparece (`usePuedeEscribir`) y la API lo rechazaría igual.
 *
 * Cada fichero lleva además su permiso de cita (`permiso-de-cita.tsx`).
 */
import * as React from "react";
import { Upload } from "lucide-react";
import { toast } from "@/lib/toast";
import { Aviso, Panel, PanelEmpty, PanelError, PanelLoading, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { AnadirDeBiblioteca } from "@/components/pursuits/anadir-de-biblioteca";
import { FilaAdjunto } from "@/components/pursuits/fila-adjunto";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { usePoliticaAdjuntos, usePursuitAdjuntos, useSubirAdjunto } from "@/hooks/use-pursuit-adjuntos";
import {
  extensionesAdmitidas,
  extensionesCitables,
  validarFichero,
  type Adjunto,
  type PoliticaAdjuntos,
} from "@/lib/adjuntos";
import { formatTamano } from "@/lib/utils";

export function AdjuntosPanel({ pursuitId }: { pursuitId: number }) {
  const politica = usePoliticaAdjuntos();
  const adjuntos = usePursuitAdjuntos(pursuitId);
  const puedeEscribir = usePuedeEscribir();
  const subir = useSubirAdjunto(pursuitId);
  const selector = React.useRef<HTMLInputElement>(null);
  const idTitulo = React.useId();
  const [enBiblioteca, setEnBiblioteca] = React.useState(false);

  const almacen = politica.data?.almacen_disponible ?? false;
  const admitidas = politica.data ? extensionesAdmitidas(politica.data) : [];

  const elegir = (evento: React.ChangeEvent<HTMLInputElement>) => {
    const fichero = evento.target.files?.[0];
    // Se vacía el selector siempre: elegir otra vez el mismo fichero tras un
    // fallo tiene que volver a disparar `change`.
    evento.target.value = "";
    if (!fichero || !politica.data) return;
    const validacion = validarFichero(fichero, politica.data);
    if (!validacion.ok) {
      toast.error(`No se puede subir «${fichero.name}»`, { description: validacion.motivo });
      return;
    }
    subir.mutate(
      { fichero, contentType: validacion.contentType },
      {
        onSuccess: () => toast.success(`«${fichero.name}» adjuntado a la oportunidad`),
      },
    );
  };

  const ofreceSubida = puedeEscribir && almacen;

  return (
    <Panel>
      <section aria-labelledby={idTitulo}>
        <PanelTitle
          id={idTitulo}
          title="Adjuntos del equipo"
          hint="La propuesta y sus anexos; solo los ve tu organización"
          // En la columna estrecha de «Oferta», los dos botones no caben junto al título.
          className="flex-wrap gap-y-1"
          actions={
            ofreceSubida ? (
              <>
                <input
                  ref={selector}
                  type="file"
                  className="hidden"
                  accept={admitidas.join(",")}
                  onChange={elegir}
                  aria-label="Elegir el fichero que se adjunta"
                />
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  aria-expanded={enBiblioteca}
                  aria-controls={enBiblioteca ? `${idTitulo}-biblioteca` : undefined}
                  onClick={() => setEnBiblioteca((abierta) => !abierta)}
                >
                  {enBiblioteca ? "Cerrar la biblioteca" : "Añadir de la biblioteca"}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={subir.isPending}
                  onClick={() => selector.current?.click()}
                >
                  <Upload aria-hidden="true" />
                  {subir.isPending ? "Subiendo…" : "Subir adjunto"}
                </Button>
              </>
            ) : undefined
          }
        />

        {politica.data && !almacen && (
          <Aviso tone="warning" title="Este entorno no guarda documentos" className="mb-3">
            No tiene almacén de documentos configurado, así que no se pueden subir adjuntos ni descargar los que
            hubiera. Lo configura quien administra la instalación.
          </Aviso>
        )}
        {politica.error && (
          <PanelError
            variant="inline"
            title="No se pudo saber si este entorno admite adjuntos"
            error={politica.error}
            onRetry={() => void politica.refetch()}
          />
        )}
        {ofreceSubida && politica.data && (
          <p className="text-muted-foreground text-tf-meta mb-3">
            Hasta {formatTamano(politica.data.max_bytes)} por fichero. Se admiten {admitidas.join(", ")}.
          </p>
        )}
        {puedeEscribir && politica.data && politica.data.indexado_max_documentos > 0 && (
          <p className="text-muted-foreground text-tf-meta mb-3">
            Puedes permitir que el Investigador y el guion de la oferta citen un adjunto: hasta{" "}
            {politica.data.indexado_max_documentos} a la vez en tu organización, de{" "}
            {formatTamano(politica.data.indexado_max_bytes)} como mucho cada uno (
            {extensionesCitables(politica.data).join(", ")}).
          </p>
        )}
        {!puedeEscribir && (
          <p className="text-muted-foreground text-tf-meta mb-3">
            Tienes acceso de lectura: puedes ver y descargar los adjuntos, pero no subir ni retirar.
          </p>
        )}

        {ofreceSubida && enBiblioteca && (
          <AnadirDeBiblioteca id={`${idTitulo}-biblioteca`} pursuitId={pursuitId} adjuntos={adjuntos.data ?? []} />
        )}

        <ListaAdjuntos
          pursuitId={pursuitId}
          adjuntos={adjuntos.data}
          cargando={adjuntos.isPending}
          error={adjuntos.error}
          onReintentar={() => void adjuntos.refetch()}
          puedeRetirar={puedeEscribir}
          puedeDescargar={almacen}
          politica={politica.data}
        />
      </section>
    </Panel>
  );
}

function ListaAdjuntos({
  pursuitId,
  adjuntos,
  cargando,
  error,
  onReintentar,
  puedeRetirar,
  puedeDescargar,
  politica,
}: {
  pursuitId: number;
  adjuntos: Adjunto[] | undefined;
  cargando: boolean;
  error: unknown;
  onReintentar: () => void;
  puedeRetirar: boolean;
  puedeDescargar: boolean;
  politica: PoliticaAdjuntos | undefined;
}) {
  if (cargando) return <PanelLoading height={96} />;
  if (error) {
    return (
      <PanelError variant="inline" title="No se pudieron cargar los adjuntos" error={error} onRetry={onReintentar} />
    );
  }
  if (!adjuntos || adjuntos.length === 0) {
    return (
      <PanelEmpty
        size="sm"
        title="Sin adjuntos todavía"
        hint="Aquí van la propuesta, los anexos o el presupuesto que prepara el equipo para esta oportunidad."
      />
    );
  }
  return (
    <ul className="divide-divider divide-y" aria-label="Adjuntos de la oportunidad">
      {adjuntos.map((adjunto) => (
        <FilaAdjunto
          key={adjunto.id}
          pursuitId={pursuitId}
          adjunto={adjunto}
          puedeRetirar={puedeRetirar}
          puedeDescargar={puedeDescargar}
          politica={politica}
        />
      ))}
    </ul>
  );
}
