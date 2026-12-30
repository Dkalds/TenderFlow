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
import type * as React from "react";
import { Mail, Pencil, Trash2 } from "lucide-react";
import { Aviso, Panel } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, formatCurrency } from "@/lib/utils";
import { nombreDeRegla, ruleToBody } from "../_hooks/use-watchlist-rules";
import { formatMatchCount } from "../_hooks/watchlist-matches";
import { BANDA_OPTIONS, FREQ_LABEL, ccaaLabel, textoCierre } from "../_hooks/watchlist-rule-options";
import type { ApiRule, CatalogosCodificados, OpcionCodificada, RuleBody } from "../_hooks/watchlist-rule-types";
import { EquipoRegla } from "./equipo-regla";

/**
 * Un criterio de la regla, en su chapa. `obvio`: el valor se entiende solo («Madrid»,
 * «Contrato menor») y el rótulo queda para el lector de pantalla.
 */
function Criterio({ label, obvio, children }: { label: string; obvio?: boolean; children: React.ReactNode }) {
  return (
    <div className="bg-secondary text-tf-meta flex min-h-6 max-w-full min-w-0 items-center gap-1.5 rounded-md px-2 py-0.5">
      <dt className={obvio ? "sr-only" : "text-muted-foreground flex-none"}>{label}</dt>
      <dd className="min-w-0 font-medium break-words">{children}</dd>
    </div>
  );
}

/** La etiqueta de un código CODICE; el código, si el catálogo no lo trae. */
function etiquetaDe(catalogo: OpcionCodificada[] | undefined, codigo: string): string {
  return catalogo?.find((o) => o.codigo === codigo)?.etiqueta ?? codigo;
}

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
  onUpdate: (id: number, body: RuleBody) => void;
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
  const cierre = textoCierre(rule.cierre_desde, rule.cierre_hasta);
  const alternar = () => onUpdate(rule.id, ruleToBody(rule, { active: !rule.active }));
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
                setConfirmando(false);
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
      <dl className={cn("flex flex-wrap gap-1.5", apagada)}>
        {rule.keyword && <Criterio label="Palabra clave">{rule.keyword}</Criterio>}
        {rule.tecnologia && <Criterio label="Tecnología">{nombreTecnologia(rule.tecnologia)}</Criterio>}
        {rule.organo && (
          <Criterio obvio label="Órgano">
            {rule.organo}
          </Criterio>
        )}
        {rule.cpv && (
          <Criterio label="CPV">
            <span className="font-mono">{rule.cpv}</span>
          </Criterio>
        )}
        {rule.min_importe != null && (
          <Criterio label="Desde">
            <span className="tf-tnum">{formatCurrency(rule.min_importe)}</span>
          </Criterio>
        )}
        {rule.max_importe != null && (
          <Criterio label="Hasta">
            <span className="tf-tnum">{formatCurrency(rule.max_importe)}</span>
          </Criterio>
        )}
        {rule.ccaa && (
          <Criterio obvio label="Comunidad">
            {ccaaLabel(rule.ccaa)}
          </Criterio>
        )}
        {rule.provincia && <Criterio label="Provincia">{rule.provincia}</Criterio>}
        {rule.procedimiento && (
          <Criterio obvio label="Procedimiento">
            {etiquetaDe(catalogos?.procedimiento, rule.procedimiento)}
          </Criterio>
        )}
        {rule.tipo_contrato && (
          <Criterio obvio label="Contrato">
            {etiquetaDe(catalogos?.tipo_contrato, rule.tipo_contrato)}
          </Criterio>
        )}
        {rule.banda_min && (
          <Criterio label={rule.visibility === "organization" ? "Banda corporativa" : "Banda de tu Radar"}>
            {BANDA_OPTIONS.find((o) => o.value === rule.banda_min)?.label ?? rule.banda_min}
          </Criterio>
        )}
        {rule.plazo_min_dias != null && (
          <Criterio label="Plazo mínimo">
            <span className="tf-tnum">{rule.plazo_min_dias} días</span>
          </Criterio>
        )}
        {cierre && (
          <Criterio label="Cierre">
            <span className="tf-tnum">{cierre}</span>
          </Criterio>
        )}
      </dl>
      {/* Cuándo y por dónde avisa no filtra nada: va aparte de los criterios. */}
      <p className="text-tf-meta text-muted-foreground mt-3 flex items-center gap-1.5">
        <Mail className="h-3.5 w-3.5 flex-none" aria-hidden="true" />
        <span className="flex-none">{FREQ_LABEL[rule.frequency]}</span>
        {propia && (
          <>
            <span aria-hidden="true">·</span>
            <span className="truncate">{rule.email ? rule.email : "Solo notificaciones en TenderFlow"}</span>
          </>
        )}
      </p>
      {rule.organization_id != null && (
        <EquipoRegla
          rule={rule}
          organizationId={rule.organization_id}
          onVisibility={(visibility) => onUpdate(rule.id, ruleToBody(rule, { visibility }))}
        />
      )}
    </Panel>
  );
}
