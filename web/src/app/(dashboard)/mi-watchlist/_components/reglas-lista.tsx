"use client";

/**
 * Listado de reglas con sus cuatro estados: cargando, fallo, vacío y con datos.
 *
 * El estado vacío no repite el botón del alta: sin reglas, el formulario ya está
 * abierto encima.
 *
 * El fallo va antes que el vacío: sin él, una carga fallida se leía como «No
 * tienes reglas», que es justo lo que no se sabe.
 *
 * Con reglas pero ninguna activa, lo dice encima: pausar la última corta el
 * resumen igual que borrarla, y la pausa también llega sola desde el enlace de
 * baja del correo. Es un estado, no un toast: sigue ahí mientras dure.
 */

import { Aviso, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import type { ApiRule, CatalogosCodificados, RuleBody } from "../_hooks/watchlist-rule-types";
import { ReglaCard } from "./regla-card";

export function ReglasLista({
  rules,
  catalogos,
  loading,
  error,
  lateral = false,
  onRetry,
  onUpdate,
  onEdit,
  onDelete,
}: {
  rules: ApiRule[] | undefined;
  catalogos?: CatalogosCodificados;
  loading: boolean;
  error?: unknown;
  /** Desde `xl` va en la columna estrecha, al lado de los resultados: una tarjeta por fila. */
  lateral?: boolean;
  onRetry?: () => void;
  onUpdate: (id: number, body: RuleBody) => void;
  onEdit: (rule: ApiRule) => void;
  onDelete: (id: number) => void;
}) {
  const ruleCount = rules?.length ?? 0;
  const propias = rules?.filter((rule) => rule.visibility !== "organization" || rule.equipo?.propia);
  const activas = propias?.filter((rule) => rule.active).length ?? 0;
  const hayError = error != null && !rules;
  const rejilla = cn("grid items-start gap-3 md:grid-cols-2 lg:grid-cols-3", lateral && "xl:grid-cols-1");

  return (
    <div>
      {/* Tan alto como la cabecera de los resultados, que lleva botones: las dos
          columnas empiezan a la misma altura. */}
      <PanelTitle
        as="h2"
        title={hayError ? "Reglas" : `Reglas (${ruleCount})`}
        className={cn(lateral && "xl:min-h-7 xl:items-center")}
      />

      {loading ? (
        <div className={rejilla}>
          {[1, 2].map((i) => (
            <Skeleton key={i} className="h-36 w-full rounded-xl" />
          ))}
        </div>
      ) : hayError ? (
        <PanelError title="No se pudieron cargar tus reglas" error={error} onRetry={onRetry} />
      ) : ruleCount === 0 ? (
        // Una línea: la pantalla no está vacía, encima va abierto el formulario.
        <PanelEmpty
          size="linea"
          title="No tienes reglas de seguimiento configuradas."
          hint="Crea una y recibirás un aviso cuando entren licitaciones que la cumplan."
        />
      ) : (
        <>
          {activas === 0 && propias?.length === ruleCount && (
            <Aviso tone="warning" className="mb-4" title="Ninguna regla activa">
              No te llegan avisos ni el resumen diario. Activa alguna con el interruptor de su tarjeta.
            </Aviso>
          )}
          <div className={rejilla}>
            {(rules ?? []).map((rule) => (
              <ReglaCard
                key={rule.id}
                rule={rule}
                catalogos={catalogos}
                ultimaActiva={rule.active && activas === 1}
                onUpdate={onUpdate}
                onEdit={onEdit}
                onDelete={onDelete}
              />
            ))}
          </div>
        </>
      )}
    </div>
  );
}
