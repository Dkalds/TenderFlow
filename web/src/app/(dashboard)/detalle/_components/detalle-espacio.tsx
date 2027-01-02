"use client";

import type { ReactNode } from "react";
import dynamic from "next/dynamic";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { pasosDeFicha } from "../_hooks/use-ficha-completa";
import type { FichaEnPantalla } from "../_hooks/use-ficha-en-pantalla";
import type { Licitacion } from "../_lib/en-plazo/filtros";

// El inspector no pinta nada hasta que se abre una fila, y arrastra los once
// bloques de la ficha (IA, documentos, eventos). Fuera del First Load de la
// tabla, que es lo que se mide al entrar.
const DetalleInspectorPanel = dynamic(() =>
  import("./detalle-inspector-panel").then((modulo) => modulo.DetalleInspectorPanel),
);
// La ficha completa arrastra los mismos bloques: tampoco entra en el First Load.
const DetalleFichaCompleta = dynamic(() =>
  import("./detalle-ficha-completa").then((modulo) => modulo.DetalleFichaCompleta),
);
// El comparador solo existe con dos filas seleccionadas y tras pulsar
// «Comparar»: su diálogo (Radix Dialog) y sus tablas llegan entonces.
const DetalleComparador = dynamic(() => import("./detalle-comparador").then((modulo) => modulo.DetalleComparador));
// La barra de selección solo existe con filas marcadas. Exportar desde ella
// importa el mismo módulo, que para entonces ya está descargado.
const DetalleSeleccion = dynamic(() => import("./detalle-seleccion").then((modulo) => modulo.DetalleSeleccion), {
  ssr: false,
});
// La franja de triaje solo existe al llegar desde un enlace del resumen diario.
const TriajeResumen = dynamic(() => import("./triaje-resumen").then((modulo) => modulo.TriajeResumen), { ssr: false });

/**
 * El sitio de la lista y de la licitación abierta: la lista con el inspector al lado, o
 * la ficha completa en su lugar. Encima, la barra de selección y el comparador.
 */
export function DetalleEspacio({
  pantalla,
  fila,
  licitacion,
  error,
  onReintentar,
  filas,
  onIr,
  seleccionadas,
  todasMarcadas,
  onAlternarTodas,
  onExportar,
  onSeguir,
  onLimpiar,
  children,
}: {
  pantalla: FichaEnPantalla;
  /** La abierta tal como está en la lista: lo que se enseña mientras llega su ficha. */
  fila: Licitacion | undefined;
  licitacion: LicitacionDetail | null;
  /** Fallo de la ficha abierta: lo dice ella misma y ofrece reintentar. */
  error: unknown;
  onReintentar: () => void;
  /** Las de la lista, en su orden: de ellas salen la anterior y la siguiente. */
  filas: ReadonlyArray<{ id_externo: string }>;
  onIr: (indice: number, id: string) => void;
  seleccionadas: readonly Licitacion[];
  todasMarcadas: boolean;
  onAlternarTodas: () => void;
  /** Exporta las seleccionadas. */
  onExportar: () => void;
  onSeguir: (ids: string[]) => void;
  onLimpiar: () => void;
  /** La lista. */
  children: ReactNode;
}) {
  const { detailId, ficha, intencion, comparando, dejarDeComparar } = pantalla;
  const limpiar = () => {
    onLimpiar();
    dejarDeComparar();
  };
  return (
    <div className="flex h-full min-h-0 flex-col">
      {intencion && detailId && (
        <TriajeResumen idExterno={detailId} intencion={intencion} onCerrar={pantalla.cerrarTriaje} />
      )}
      <div className="flex min-h-0 flex-1">
        {ficha.activa && detailId ? (
          <DetalleFichaCompleta
            idExterno={detailId}
            licitacion={licitacion}
            error={error}
            onReintentar={onReintentar}
            pasos={pasosDeFicha(filas, detailId)}
            onIr={(paso) => onIr(paso.indice, paso.id)}
            rotuloVolver={ficha.vuelta?.rotulo}
            onVolver={pantalla.volver}
          />
        ) : (
          <>
            {children}
            <DetalleInspectorPanel
              modo={pantalla.modo}
              idExterno={detailId}
              fila={fila}
              licitacion={licitacion}
              error={error}
              onReintentar={onReintentar}
              onClose={pantalla.closeDetail}
              onExpandir={ficha.abrir}
            />
          </>
        )}

        <DetalleSeleccion
          seleccionadas={seleccionadas.length}
          todasMarcadas={todasMarcadas}
          onAlternarTodas={onAlternarTodas}
          onComparar={pantalla.comparar}
          onExportar={onExportar}
          onSeguir={() => {
            onSeguir(seleccionadas.map((fila) => fila.id_externo));
            limpiar();
          }}
          onLimpiar={limpiar}
        />

        {comparando && seleccionadas.length >= 2 && (
          <DetalleComparador filas={seleccionadas} onClose={dejarDeComparar} />
        )}
      </div>
    </div>
  );
}
