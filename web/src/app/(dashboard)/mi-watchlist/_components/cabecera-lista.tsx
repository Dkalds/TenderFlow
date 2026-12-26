"use client";

import { Download } from "lucide-react";
import { PanelTitle, Segmented } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { estadoLabel } from "@/lib/estados";
import { csvBlob, descargarBlob } from "@/lib/export";
import type { LicitacionDeFila } from "./fila-licitacion";

export type OrdenLista = "plazo" | "recientes";

type FilaExportable = LicitacionDeFila & { estado?: string | null; fecha_publicacion?: string | null };

/** Título de una lista, con su orden y su exportación. */
export function CabeceraLista<F extends FilaExportable>({
  titulo,
  resumen,
  orden,
  onOrden,
  recientes,
  recurso,
  filas,
  columna,
}: {
  titulo: string;
  resumen?: string;
  orden: OrdenLista;
  onOrden: (orden: OrdenLista) => void;
  /** Cómo se llama aquí el orden por fecha («Más recientes», «Últimos marcados»). */
  recientes: string;
  recurso: "favoritos" | "resultados-reglas";
  /** Las filas en el orden en que se ven; sin ninguna no hay ni orden ni CSV. */
  filas: readonly F[];
  /** La columna propia de cada lista en el CSV. */
  columna: { titulo: string; valor: (fila: F) => string | null | undefined };
}) {
  const exportar = () =>
    descargarBlob(
      `${recurso}.csv`,
      csvBlob([
        ["Expediente", "Título", "Importe", "Estado", "Fecha límite", "Publicación", columna.titulo],
        ...filas.map((fila) => [
          fila.id_externo,
          fila.titulo,
          fila.importe,
          fila.estado ? estadoLabel(fila.estado) : null,
          fila.fecha_limite,
          fila.fecha_publicacion,
          columna.valor(fila),
        ]),
      ]),
      recurso,
    );
  return (
    <PanelTitle
      as="h2"
      title={titulo}
      hint={resumen}
      actions={
        filas.length > 0 && (
          <>
            <Segmented
              aria-label="Ordenar"
              value={orden}
              onChange={onOrden}
              options={[
                { value: "plazo", label: "Por plazo" },
                { value: "recientes", label: recientes },
              ]}
            />
            <Button variant="outline" size="sm" onClick={exportar}>
              <Download aria-hidden="true" />
              Exportar CSV
            </Button>
          </>
        )
      }
    />
  );
}
