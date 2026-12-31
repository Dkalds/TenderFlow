"use client";

/**
 * Tarjeta de una regla: todos sus criterios, cuántas abiertas trae, el
 * interruptor de sus avisos y editar o eliminar.
 *
 * Los controles no llevan texto visible y sí `aria-label` + `Tooltip`: sin
 * etiqueta accesible un lector de pantalla anuncia «botón» varias veces seguidas
 * y no hay forma de saber cuál elimina. La regla `jsx-a11y/
 * control-has-associated-label` de `oxlint.config.ts` lo bloquea en CI
 * precisamente por esto.
 *
 * Eliminar pide confirmación en la propia tarjeta: borrar no se deshace, y la
 * alerta por defecto no vuelve a crearse. Si es la única regla activa, la
 * confirmación dice que con ella se va el resumen diario y ofrece desactivarla,
 * que corta el correo sin perder la regla.
 */

import { useRef, useState } from "react";
import { Mail, Pencil, Trash2 } from "lucide-react";
import { Aviso, Panel, Segmented } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { nombreDeRegla } from "../_hooks/use-watchlist-rules";
import { formatMatchCount } from "../_hooks/watchlist-matches";
import { FREQ_CORTA, FREQ_LABEL } from "../_hooks/watchlist-rule-options";
import type { ApiRule, CatalogosCodificados, RuleBody } from "../_hooks/watchlist-rule-types";
import { CriteriosDeRegla } from "./criterios-regla";
import { EquipoRegla } from "./equipo-regla";

export function ReglaCard({
  rule,
  catalogos,
  ultimaActiva = false,
  onUpdate,
  onEdit,
  onDelete,
}: {
  rule: ApiRule;
  /** Catálogos CODICE de `/meta/filters`, para leer el procedimiento y el tipo de contrato. */
  catalogos?: CatalogosCodificados;
  /** Es la única regla activa de la persona: sin ella no le llega el resumen. */
  ultimaActiva?: boolean;
  onUpdate: (id: number, cambio: Partial<RuleBody>) => void;
  onEdit: (rule: ApiRule) => void;
  onDelete: (id: number) => void;
}) {
  const [confirmando, setConfirmando] = useState(false);
  // Al cerrar el aviso sin borrar, el foco vuelve a la papelera: el botón que
  // lo tenía desaparece con el aviso y el teclado caía en `body`.
  const papelera = useRef<HTMLButtonElement>(null);
  const cerrarAviso = () => {
    setConfirmando(false);
    papelera.current?.focus();
  };
  const nombre = nombreDeRegla(rule) ?? "Regla";
  const propia = rule.visibility !== "organization" || rule.equipo?.propia;
  const alternar = () => onUpdate(rule.id, { active: !rule.active });
  // La pausa se dice con texto gris y su chapa, no con opacidad: al 50 % nada
  // de la tarjeta llegaba al contraste AA.
  const apagada = !rule.active && "text-muted-foreground";
  return (
    <Panel>
      <div className={cn("mb-3 flex items-start justify-between gap-2", apagada)}>
        <div className="min-w-0 flex-1">
          <h3 className="text-tf-body leading-snug font-semibold break-words">{nombre}</h3>
          {/* Lo que casa y sigue a tiempo, sin duplicados: lo mismo que lista
              «Resultados de tus reglas». La API acota el conteo; al tope se
              pinta «999+», no un falso exacto. */}
          <div className="text-tf-meta text-muted-foreground mt-1 flex flex-wrap items-center gap-2">
            <p>
              <span
                className={cn("tf-tnum font-display text-tf-title font-semibold", rule.active && "text-foreground")}
              >
                {formatMatchCount(rule.match_count)}
              </span>{" "}
              {rule.match_count === 1 ? "abierta" : "abiertas"}
            </p>
            {!rule.active && <Badge size="sm">En pausa</Badge>}
          </div>
        </div>
        {!propia ? (
          <Badge variant="outline">Del equipo</Badge>
        ) : (
          <div className="-mt-1 -mr-1.5 flex flex-none items-center gap-0.5">
            {/* Etiqueta fija: el estado lo dice el interruptor. Sin `Tooltip`, que
                pisa su `data-state` y lo deja sin color. */}
            <Switch
              className="mr-1"
              aria-label={`Avisos de ${nombre}`}
              checked={rule.active}
              onCheckedChange={alternar}
            />
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  className="text-muted-foreground"
                  aria-label="Editar regla"
                  onClick={() => onEdit(rule)}
                >
                  <Pencil aria-hidden="true" />
                </Button>
              </TooltipTrigger>
              <TooltipContent>Editar regla</TooltipContent>
            </Tooltip>
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  className="text-muted-foreground hover:text-destructive"
                  ref={papelera}
                  aria-label="Eliminar regla"
                  aria-expanded={confirmando}
                  onClick={() => setConfirmando(true)}
                >
                  <Trash2 aria-hidden="true" />
                </Button>
              </TooltipTrigger>
              <TooltipContent>Eliminar</TooltipContent>
            </Tooltip>
          </div>
        )}
      </div>
      {propia && confirmando && (
        <Aviso
          tone={ultimaActiva ? "warning" : "danger"}
          role="alert"
          className="mb-2.5"
          title={ultimaActiva ? "Es tu única regla activa" : "¿Eliminar esta regla?"}
        >
          <p>
            {ultimaActiva
              ? "Sin ella dejas de recibir avisos y el resumen diario. Eliminarla no se puede deshacer; si solo quieres parar el correo, desactívala."
              : "Eliminarla no se puede deshacer."}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <Button
              variant="destructive"
              size="sm"
              onClick={() => {
                cerrarAviso();
                onDelete(rule.id);
              }}
            >
              Sí, eliminar
            </Button>
            {ultimaActiva && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  cerrarAviso();
                  alternar();
                }}
              >
                Desactivar
              </Button>
            )}
            <Button variant="ghost" size="sm" onClick={cerrarAviso}>
              Cancelar
            </Button>
          </div>
        </Aviso>
      )}
      <CriteriosDeRegla rule={rule} catalogos={catalogos} className={cn(apagada)} />
      {/* Cuándo y por dónde avisa no filtra nada: va aparte de los criterios. */}
      <div className="text-tf-meta text-muted-foreground mt-3 flex flex-wrap items-center gap-x-3 gap-y-2">
        {propia ? (
          <>
            <Segmented
              aria-label="Cada cuánto te avisamos"
              value={rule.frequency}
              onChange={(frequency) => onUpdate(rule.id, { frequency })}
              options={FREQ_CORTA}
            />
            <p className="flex min-w-0 items-center gap-1.5">
              <Mail className="h-3.5 w-3.5 flex-none" aria-hidden="true" />
              <span className="truncate">{rule.email ? rule.email : "Solo notificaciones en Outvey"}</span>
            </p>
          </>
        ) : (
          <p>{FREQ_LABEL[rule.frequency]}</p>
        )}
      </div>
      {rule.organization_id != null && (
        <EquipoRegla
          rule={rule}
          organizationId={rule.organization_id}
          onVisibility={(visibility) => onUpdate(rule.id, { visibility })}
        />
      )}
    </Panel>
  );
}
