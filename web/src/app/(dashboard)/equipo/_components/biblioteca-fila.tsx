"use client";

/** Un documento de la biblioteca: descargar, corregir su ficha y borrarlo en dos pasos. */

import * as React from "react";
import { Download, Pencil, Trash2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useBorrarDocumento, useCorregirDocumento, useDescargarDocumento } from "@/hooks/use-biblioteca";
import { TIPO_BIBLIOTECA_LABELS, type DocumentoBiblioteca } from "@/lib/biblioteca";
import { toast } from "@/lib/toast";
import { formatDate, formatTamano } from "@/lib/utils";
import { estadoDeVigencia } from "@/lib/vigencia";
import { FormularioDocumento } from "./biblioteca-formulario";

export function FilaDocumento({
  organizationId,
  documento,
  puedeEscribir,
  hayAlmacen,
}: {
  organizationId: number;
  documento: DocumentoBiblioteca;
  puedeEscribir: boolean;
  hayAlmacen: boolean;
}) {
  const descargar = useDescargarDocumento(organizationId);
  const corregir = useCorregirDocumento(organizationId);
  const borrar = useBorrarDocumento(organizationId);
  const [modo, setModo] = React.useState<"ver" | "corregir" | "borrar">("ver");
  const { texto, tono } = estadoDeVigencia(documento);
  const autor = documento.uploaded_by_name ?? "alguien que ya no está en el equipo";

  if (modo === "corregir") {
    return (
      <li className="py-3">
        <FormularioDocumento
          organizationId={organizationId}
          documento={documento}
          guardando={corregir.isPending}
          onCancelar={() => setModo("ver")}
          onGuardar={({ datos }) =>
            corregir.mutate(
              { documentoId: documento.id, datos },
              {
                onSuccess: () => {
                  setModo("ver");
                  toast.success("Documento corregido");
                },
              },
            )
          }
        />
      </li>
    );
  }

  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1.5 py-2.5">
      <div className="min-w-0 flex-1 basis-56">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="min-w-0 break-words text-tf-body font-medium">{documento.titulo}</span>
          <Badge variant={tono} size="sm">
            {texto}
          </Badge>
        </p>
        <p className="break-words text-tf-meta text-muted-foreground">
          {TIPO_BIBLIOTECA_LABELS[documento.tipo]} · {documento.filename} · {formatTamano(documento.size_bytes)} · subido
          por {autor} el {formatDate(documento.created_at)}
        </p>
        <Acredita documento={documento} />
      </div>
      {modo === "borrar" ? (
        <div
          role="group"
          aria-label={`Confirmar borrado de ${documento.titulo}`}
          className="flex w-full flex-wrap items-center gap-1.5 text-tf-meta"
        >
          <span className="text-muted-foreground">
            Se borra el fichero y no se puede deshacer. Las copias que ya estén en una oportunidad se quedan.
          </span>
          <Button
            type="button"
            size="sm"
            variant="destructive"
            disabled={borrar.isPending}
            onClick={() =>
              borrar.mutate(documento.id, {
                onSuccess: () => toast.success(`«${documento.titulo}» borrado de la biblioteca`),
                onError: () => setModo("ver"),
              })
            }
          >
            Borrar
          </Button>
          <Button type="button" size="sm" variant="ghost" onClick={() => setModo("ver")}>
            Cancelar
          </Button>
        </div>
      ) : (
        <div className="flex flex-none items-center gap-1.5">
          {hayAlmacen && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={descargar.isPending}
              aria-label={`Descargar ${documento.titulo}`}
              onClick={() => descargar.mutate(documento)}
            >
              <Download aria-hidden="true" />
              Descargar
            </Button>
          )}
          {puedeEscribir && (
            <>
              <Button
                type="button"
                size="icon-sm"
                variant="ghost"
                aria-label={`Corregir ${documento.titulo}`}
                className="text-muted-foreground"
                onClick={() => setModo("corregir")}
              >
                <Pencil aria-hidden="true" />
              </Button>
              <Button
                type="button"
                size="icon-sm"
                variant="ghost"
                aria-label={`Borrar ${documento.titulo}`}
                className="text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                onClick={() => setModo("borrar")}
              >
                <Trash2 aria-hidden="true" />
              </Button>
            </>
          )}
        </div>
      )}
    </li>
  );
}

/** Con qué certificación del perfil se corresponde, y si las dos fechas no coinciden. */
function Acredita({ documento }: { documento: DocumentoBiblioteca }) {
  if (!documento.certificacion) return null;
  const declarada = documento.certificacion.vigente_hasta;
  return (
    <p className="text-tf-meta text-muted-foreground">
      {declarada && declarada !== documento.vigente_hasta
        ? `Acredita una certificación del perfil de capacidad, que allí consta vigente hasta el ${formatDate(declarada)}: revisa cuál es la fecha buena.`
        : "Acredita una certificación del perfil de capacidad."}
    </p>
  );
}
