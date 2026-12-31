"use client";

/**
 * El coste de la oferta, escrito por el equipo (CU-44).
 *
 * Las líneas se guardan todas juntas y el margen lo calcula la API, así que
 * mientras hay cambios sin guardar se dice que las cifras que se ven son las del
 * último coste guardado.
 */

import * as React from "react";
import { Plus } from "lucide-react";
import { toast } from "@/lib/toast";
import { Aviso, PanelEmpty } from "@/components/console/panel";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { BotonCita } from "@/components/pliego/tarifas-presupuesto";
import { CosteLineas } from "@/components/pursuits/coste-lineas";
import { Button } from "@/components/ui/button";
import { useGuardarCostes, type CosteOferta } from "@/hooks/use-pursuit-costes";
import type { EvidenceRef } from "@/lib/api-types";
import {
  conceptoDe,
  cuerpoDe,
  erroresDe,
  filaDeSugerencia,
  filaNueva,
  filasDe,
  huella,
  type ErroresFila,
  type FilaCoste,
  type SugerenciaCoste,
} from "@/lib/coste-oferta";
import { formatNumber } from "@/lib/utils";

function detalle(s: SugerenciaCoste): string {
  return [
    s.horas != null ? `${formatNumber(s.horas)} horas estimadas` : null,
    s.personas != null ? `${s.personas} ${s.personas === 1 ? "persona" : "personas"}` : null,
    s.tarifa_maxima_eur_hora != null ? `tarifa máxima ${formatNumber(s.tarifa_maxima_eur_hora)} €/h` : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

function Sugerencias({
  licitacionId,
  sugerencias,
  filas,
  deUnLote,
  onAnadir,
}: {
  licitacionId: string;
  deUnLote: boolean;
  sugerencias: readonly SugerenciaCoste[];
  filas: readonly FilaCoste[];
  onAnadir: (sugerencia: SugerenciaCoste) => void;
}) {
  const [cita, setCita] = React.useState<EvidenceRef | null>(null);
  const puestos = new Set(filas.map((fila) => fila.concepto));
  const id = React.useId();
  return (
    <section aria-labelledby={id} className="border-divider-subtle border-t pt-4">
      <h3 id={id} className="text-tf-body font-semibold">
        Perfiles que pide el pliego
      </h3>
      <p className="text-tf-meta text-muted-foreground mt-0.5 max-w-prose">
        Añádelos como línea de partida y pon lo que te cuestan. La tarifa máxima del pliego es un precio, no tu coste, y
        no se rellena.
        {deUnLote && " Son del expediente completo: ajusta las horas a tu lote."}
      </p>
      <ul className="divide-divider-subtle mt-2 divide-y">
        {sugerencias.map((s) => (
          <li key={s.concepto} className="text-tf-meta flex flex-wrap items-center gap-x-3 gap-y-1 py-1.5">
            <span className="min-w-0 flex-1 basis-48">
              <span className="text-tf-body">{s.concepto}</span>
              {detalle(s) && <span className="text-muted-foreground block">{detalle(s)}</span>}
            </span>
            <BotonCita evidencia={s.evidencia} onVer={setCita} que={s.concepto} />
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={puestos.has(conceptoDe(s))}
              aria-label={`Añadir ${s.concepto} al coste`}
              onClick={() => onAnadir(s)}
            >
              {puestos.has(conceptoDe(s)) ? "Añadido" : "Añadir"}
            </Button>
          </li>
        ))}
      </ul>
      <PaginaPliegoDialog licitacionId={licitacionId} cita={cita} onClose={() => setCita(null)} />
    </section>
  );
}

export function CosteEditor({
  coste,
  pursuitId,
  licitacionId,
  onEditando,
}: {
  coste: CosteOferta;
  pursuitId: number;
  licitacionId: string;
  /** `true` al tocar una línea; `false` al terminar. */
  onEditando: (editando: boolean) => void;
}) {
  const guardar = useGuardarCostes(pursuitId);
  const guardadas = React.useMemo(() => filasDe(coste.lineas ?? []), [coste.lineas]);
  // `base`: la huella de lo guardado cuando se empezó a editar. Si cambia por
  // debajo es que otra persona guardó, y hay que decirlo antes de pisarla.
  const [borrador, setBorrador] = React.useState<{ base: string; filas: FilaCoste[] } | null>(null);
  const [errores, setErrores] = React.useState<Record<string, ErroresFila>>({});
  const filas = borrador?.filas ?? guardadas;
  const huellaGuardada = huella(guardadas);
  const sucio = borrador != null && huella(borrador.filas) !== huellaGuardada;
  const pisaria = sucio && borrador.base !== huellaGuardada;

  const cambiar = (nuevas: FilaCoste[]) => {
    setBorrador((actual) => ({ base: actual?.base ?? huellaGuardada, filas: nuevas }));
    setErrores({});
    onEditando(true);
  };
  const descartar = () => {
    setBorrador(null);
    setErrores({});
  };
  const enviar = (event: React.FormEvent) => {
    event.preventDefault();
    const conError = filas.map((fila) => [fila.id, erroresDe(fila)] as const).filter(([, e]) => Object.keys(e).length);
    if (conError.length) {
      setErrores(Object.fromEntries(conError));
      return;
    }
    guardar.mutate(
      { expected_version: coste.version, lineas: cuerpoDe(filas) },
      {
        onSuccess: () => {
          setBorrador(null);
          onEditando(false);
          toast.success(filas.length ? "Coste guardado" : "Coste vaciado");
        },
      },
    );
  };

  const sugerencias = coste.sugerencias ?? [];
  const anadir = (cambios?: Partial<FilaCoste>) => cambiar([...filas, filaNueva(cambios)]);

  return (
    <div className="space-y-4 px-4 pb-4 md:px-5">
      <form onSubmit={enviar} noValidate className="space-y-3">
        {sucio && coste.resumen ? (
          <p role="status" className="text-tf-meta text-warning">
            Tienes cambios sin guardar: las cifras de esta pantalla son del último coste guardado.
          </p>
        ) : null}
        {filas.length === 0 ? (
          <PanelEmpty
            size="linea"
            title="Falta el coste de la oferta"
            hint="Añade lo que te cuesta ejecutar el contrato y verás el margen de tu oferta prevista y de cada escenario."
          />
        ) : (
          <CosteLineas filas={filas} errores={errores} onCambio={cambiar} />
        )}
        {pisaria && (
          <Aviso
            tone="warning"
            title="Alguien del equipo ha guardado otras líneas mientras editabas"
            action={
              <Button type="button" size="sm" variant="outline" onClick={descartar}>
                Ver las suyas
              </Button>
            }
          >
            Si guardas, las tuyas sustituyen a las suyas.
          </Aviso>
        )}
        {Object.keys(errores).length > 0 && (
          <p role="alert" className="text-tf-meta text-destructive">
            Revisa las líneas marcadas antes de guardar.
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button type="button" size="sm" variant="outline" onClick={() => anadir()}>
            <Plus aria-hidden="true" />
            Añadir línea
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => anadir({ forma: "porcentaje", categoria: "indirectos", concepto: "Gastos generales" })}
          >
            <Plus aria-hidden="true" />
            Añadir indirectos en %
          </Button>
          {!sucio && guardadas.length > 0 ? (
            <Button type="button" size="sm" variant="ghost" className="ml-auto" onClick={() => onEditando(false)}>
              Cerrar
            </Button>
          ) : null}
          {sucio && (
            <div className="ml-auto flex gap-2">
              <Button type="button" size="sm" variant="ghost" onClick={descartar} disabled={guardar.isPending}>
                Descartar
              </Button>
              <Button type="submit" size="sm" disabled={guardar.isPending}>
                {guardar.isPending ? "Guardando…" : "Guardar coste"}
              </Button>
            </div>
          )}
        </div>
      </form>
      {sugerencias.length > 0 && (
        <Sugerencias
          licitacionId={licitacionId}
          sugerencias={sugerencias}
          filas={filas}
          deUnLote={coste.presupuesto.ambito === "lote"}
          onAnadir={(s) => cambiar([...filas, filaDeSugerencia(s)])}
        />
      )}
    </div>
  );
}
