"use client";

/**
 * Biblioteca de documentos de la organización (CU-45): certificados, currículos y
 * memorias que se repiten en cada oferta. Va junto al perfil de capacidad porque
 * es su otra mitad: allí se declara qué se puede acreditar, aquí está el papel.
 *
 * Desde aquí se guardan; se usan en la oportunidad, donde «Añadir de la
 * biblioteca» copia el documento entre sus adjuntos.
 */

import * as React from "react";
import { Aviso, Panel, PanelEmpty, PanelError, PanelLoading, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useBiblioteca, useSubirDocumento } from "@/hooks/use-biblioteca";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { usePoliticaAdjuntos } from "@/hooks/use-pursuit-adjuntos";
import {
  TIPO_BIBLIOTECA_LABELS,
  TIPOS_BIBLIOTECA,
  type DocumentoBiblioteca,
  type TipoDocumentoBiblioteca,
} from "@/lib/biblioteca";
import { toast } from "@/lib/toast";
import { FilaDocumento } from "./biblioteca-fila";
import { FormularioDocumento, type EnvioDocumento } from "./biblioteca-formulario";

const TODOS = "todos";

export function BibliotecaCard({ organizationId }: { organizationId: number }) {
  const politica = usePoliticaAdjuntos();
  const biblioteca = useBiblioteca(organizationId);
  const subir = useSubirDocumento(organizationId);
  const puedeEscribir = usePuedeEscribir();
  const [subiendo, setSubiendo] = React.useState(false);
  const idTitulo = React.useId();

  const almacen = politica.data?.almacen_disponible ?? false;
  const documentos = biblioteca.data ?? [];

  const guardar = ({ datos, fichero, contentType }: EnvioDocumento) => {
    if (!fichero) return;
    subir.mutate(
      { fichero, contentType, datos },
      {
        onSuccess: (documento) => {
          setSubiendo(false);
          toast.success(`«${documento.titulo}» guardado en la biblioteca`);
        },
      },
    );
  };

  return (
    // Enfocable como `PanelAnclado`, que no lleva acciones en el título.
    <Panel id="biblioteca" tabIndex={-1}>
      <section aria-labelledby={idTitulo}>
        <PanelTitle
          id={idTitulo}
          title="Biblioteca de documentos"
          actions={
            puedeEscribir && almacen && !subiendo ? (
              <Button type="button" size="sm" variant="outline" onClick={() => setSubiendo(true)}>
                Subir documento
              </Button>
            ) : undefined
          }
        />
        <p className="text-tf-meta text-muted-foreground mb-3">
          Los certificados, currículos y memorias que se repiten en cada oferta. En una oportunidad se añaden desde sus
          adjuntos. Solo los ve tu organización.
        </p>

        <div className="space-y-3">
          {politica.data && !almacen && (
            <Aviso tone="warning" title="Este entorno no guarda documentos">
              No tiene almacén de documentos configurado, así que no se pueden subir ni descargar. Lo configura quien
              administra la instalación.
            </Aviso>
          )}
          {politica.error && (
            <PanelError
              variant="inline"
              title="No se pudo saber si este entorno admite documentos"
              error={politica.error}
              onRetry={() => void politica.refetch()}
            />
          )}
          {subiendo && politica.data && (
            <FormularioDocumento
              organizationId={organizationId}
              politica={politica.data}
              guardando={subir.isPending}
              onCancelar={() => setSubiendo(false)}
              onGuardar={guardar}
            />
          )}
          {biblioteca.isPending ? (
            <PanelLoading height={96} />
          ) : biblioteca.error ? (
            <PanelError
              variant="inline"
              title="No se pudo cargar la biblioteca"
              error={biblioteca.error}
              onRetry={() => void biblioteca.refetch()}
            />
          ) : documentos.length === 0 ? (
            <PanelEmpty
              size="sm"
              title="La biblioteca está vacía"
              hint={
                puedeEscribir
                  ? "Sube el primer certificado o currículum y lo tendrás a mano en la próxima oferta."
                  : "Cuando alguien del equipo suba un documento, podrás verlo y descargarlo aquí."
              }
            />
          ) : (
            <Documentos
              organizationId={organizationId}
              documentos={documentos}
              puedeEscribir={puedeEscribir}
              hayAlmacen={almacen}
            />
          )}
        </div>
      </section>
    </Panel>
  );
}

function Documentos({
  organizationId,
  documentos,
  puedeEscribir,
  hayAlmacen,
}: {
  organizationId: number;
  documentos: DocumentoBiblioteca[];
  puedeEscribir: boolean;
  hayAlmacen: boolean;
}) {
  const [tipo, setTipo] = React.useState<TipoDocumentoBiblioteca | typeof TODOS>(TODOS);
  const visibles = tipo === TODOS ? documentos : documentos.filter((documento) => documento.tipo === tipo);
  return (
    <>
      <AvisoCaducidad documentos={documentos} />
      <Select value={tipo} onValueChange={(valor) => setTipo(valor as typeof tipo)}>
        <SelectTrigger aria-label="Filtrar por tipo" className="text-tf-meta h-8 w-full sm:w-52">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={TODOS}>Todos los tipos</SelectItem>
          {TIPOS_BIBLIOTECA.map((opcion) => (
            <SelectItem key={opcion} value={opcion}>
              {TIPO_BIBLIOTECA_LABELS[opcion]}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {visibles.length === 0 ? (
        <PanelEmpty size="sm" title="No hay documentos de este tipo" />
      ) : (
        <ul className="divide-divider divide-y" aria-label="Documentos de la biblioteca">
          {visibles.map((documento) => (
            <FilaDocumento
              key={documento.id}
              organizationId={organizationId}
              documento={documento}
              puedeEscribir={puedeEscribir}
              hayAlmacen={hayAlmacen}
            />
          ))}
        </ul>
      )}
      {!puedeEscribir && (
        <p className="text-tf-meta text-muted-foreground">
          Tienes acceso de lectura: puedes ver y descargar los documentos, pero no subirlos ni borrarlos.
        </p>
      )}
    </>
  );
}

/** Sobre toda la biblioteca, no sobre lo filtrado: es lo que hay que renovar. */
function AvisoCaducidad({ documentos }: { documentos: DocumentoBiblioteca[] }) {
  const caducados = documentos.filter((documento) => documento.estado === "caducado").length;
  const pronto = documentos.filter((documento) => documento.estado === "caduca_pronto").length;
  if (caducados + pronto === 0) return null;
  const yaNoValen = `${caducados} ${caducados === 1 ? "documento caducado" : "documentos caducados"}`;
  const porCaducar = pronto === 1 ? "que caduca pronto" : "que caducan pronto";
  return (
    <Aviso tone={caducados ? "danger" : "warning"} role="note">
      Hay{" "}
      {caducados === 0
        ? `${pronto} ${pronto === 1 ? "documento" : "documentos"} ${porCaducar}`
        : pronto === 0
          ? yaNoValen
          : `${yaNoValen} y ${pronto} ${porCaducar}`}
      . Sube el renovado antes de la próxima oferta.
    </Aviso>
  );
}
