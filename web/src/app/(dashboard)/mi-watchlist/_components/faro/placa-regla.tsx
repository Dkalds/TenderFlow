"use client";

import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { cn, formatNumber } from "@/lib/utils";
import { nombreDeRegla } from "../../_hooks/use-watchlist-rules";
import { formatMatchCount } from "../../_hooks/watchlist-matches";
import { FREQ_CORTA } from "../../_hooks/watchlist-rule-options";
import type { ApiRule, RuleBody } from "../../_hooks/watchlist-rule-types";
import { criteriosExtra } from "../../_lib/vigilancia";

const CIFRA = "tf-tnum font-display text-tf-display min-w-9 flex-none text-right leading-none font-semibold";

/** Adónde vuelve el foco al dejar de mirar una regla a solas. */
export const idDePlaca = (id: number) => `placa-${id}`;

/** Una regla al final de su haz: cuántas abiertas trae, cuántas esperan y su interruptor. Pulsarla la mira a solas. */
export function PlacaRegla({
  regla,
  pendientes,
  enFoco,
  holgada,
  onEnfocar,
  onCambiar,
}: {
  regla: ApiRule;
  /** Las que trae y nadie ha mirado. */
  pendientes: number;
  enFoco: boolean;
  /** Hay pocas y el nombre cabe en dos líneas. */
  holgada: boolean;
  onEnfocar: () => void;
  onCambiar: (id: number, cambio: Partial<RuleBody>) => void;
}) {
  const nombre = nombreDeRegla(regla) ?? "Regla sin nombre";
  const extra = criteriosExtra(regla);
  const propia = regla.visibility !== "organization" || regla.equipo?.propia;
  return (
    <li
      className={cn(
        "flex min-w-0 items-center gap-1 rounded-xl py-1 pr-1.5 transition-colors",
        enFoco ? "bg-rail-hover" : "hover:bg-rail-hover/60",
      )}
    >
      <button
        type="button"
        id={idDePlaca(regla.id)}
        aria-pressed={enFoco}
        onClick={onEnfocar}
        className="flex min-h-11 min-w-0 flex-1 cursor-pointer items-center gap-2 rounded-xl pl-1 text-left"
      >
        <span className={cn(CIFRA, !regla.active && "text-rail-muted")}>{formatMatchCount(regla.match_count)}</span>
        <span className="min-w-0 leading-tight">
          <span className="sr-only">{regla.match_count === 1 ? "abierta" : "abiertas"} de </span>
          <span className={cn("text-tf-body block font-semibold", holgada ? "line-clamp-2" : "truncate")}>
            {nombre}
          </span>
          {extra && <span className="text-tf-micro block truncate">{extra}</span>}
          {pendientes > 0 ? (
            <span className="text-tf-micro text-sol block">{formatNumber(pendientes)} por mirar</span>
          ) : (
            <span className="text-tf-micro text-rail-muted block">
              {regla.active ? FREQ_CORTA.find(({ value }) => value === regla.frequency)?.label : "En pausa"}
            </span>
          )}
        </span>
      </button>
      {propia ? (
        <Switch
          aria-label={`Avisos de ${nombre}`}
          checked={regla.active}
          onCheckedChange={(active) => onCambiar(regla.id, { active })}
        />
      ) : (
        <span className="text-tf-micro text-rail-muted flex-none">Del equipo</span>
      )}
    </li>
  );
}

/** Lo que nadie vigila todavía: cuántas hay abiertas y el botón de encenderlo. */
export function PlacaSugerida({
  regla,
  holgada,
  disabled,
  onEncender,
}: {
  regla: ApiRule;
  holgada: boolean;
  disabled: boolean;
  onEncender: () => void;
}) {
  const nombre = nombreDeRegla(regla) ?? "Tu ámbito";
  return (
    <li className="flex min-w-0 items-center gap-2 py-1 pl-1">
      <span className={cn(CIFRA, "text-rail-muted")}>{formatMatchCount(regla.match_count)}</span>
      <div className="min-w-0">
        <p className={cn("text-tf-body leading-tight font-semibold", holgada ? "line-clamp-2" : "truncate")}>
          <span className="sr-only">{regla.match_count === 1 ? "abierta" : "abiertas"} de </span>
          {nombre}
        </p>
        <div className="mt-1 flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            aria-label={`Encender ${nombre}`}
            disabled={disabled}
            onClick={onEncender}
          >
            Encender
          </Button>
          <span className="text-tf-micro text-rail-muted">Sin vigilar</span>
        </div>
      </div>
    </li>
  );
}
