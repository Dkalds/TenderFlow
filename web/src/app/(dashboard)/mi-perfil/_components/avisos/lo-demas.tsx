"use client";

/**
 * «Lo demás»: los avisos que no salen de tu perfil, por grupo. Una elección para
 * todo el grupo, y dentro, la de cada aviso. Qué avisos hay, en qué grupo y por
 * dónde pueden salir lo dice la API: solo se ofrece lo que tiene efecto.
 */

import { useId, useState } from "react";
import { ChevronDown } from "lucide-react";
import { Panel, PanelEmpty, PanelTitle } from "@/components/console/panel";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import type { NotificationPreference, NotificationPreferencesResult } from "@/lib/api-types";
import { cn } from "@/lib/utils";
import {
  cambiosDeGrupo,
  cambiosHacia,
  frecuenciaDe,
  gruposDe,
  SALIDAS,
  salidaDe,
  salidaDeGrupo,
  salidasDe,
  salidasDeGrupo,
  type Grupo,
  type Salida,
} from "../../_lib/avisos";
import { Opciones } from "./opciones";

interface Props {
  prefs: NotificationPreferencesResult;
  onGuardar: (cambios: NotificationPreference[]) => void;
}

function GrupoDeAvisos({ grupo, prefs, onGuardar }: Props & { grupo: Grupo }) {
  const [abierto, setAbierto] = useState(false);
  const id = useId();
  const salida = salidaDeGrupo(prefs, grupo);
  const salidas = salidasDeGrupo(grupo);
  const cuantos = `${grupo.tipos.length} ${grupo.tipos.length === 1 ? "aviso" : "avisos"}`;

  return (
    <li className="py-3.5 first:pt-0 last:pb-0">
      <h3>
        <button
          type="button"
          aria-expanded={abierto}
          aria-controls={id}
          onClick={() => setAbierto(!abierto)}
          className="text-tf-body flex min-h-7 w-full cursor-pointer items-center gap-2 rounded-md text-left"
        >
          <span className="font-semibold">{grupo.nombre}</span>
          <span className="text-muted-foreground flex-1">{salida ? cuantos : `${cuantos}, cada uno a su manera`}</span>
          <ChevronDown
            aria-hidden="true"
            className={cn("text-muted-foreground h-4 w-4 transition-[rotate] duration-200", abierto && "rotate-180")}
          />
        </button>
      </h3>
      <Opciones<Salida>
        etiqueta={grupo.nombre}
        valor={salida}
        onElegir={(elegida) => onGuardar(cambiosDeGrupo(prefs, grupo, elegida))}
        opciones={SALIDAS.filter(({ valor }) => salidas.includes(valor))}
        className="bg-muted mt-2 flex gap-0.5 rounded-md p-1"
        claseOpcion={(elegida) =>
          cn(
            "min-h-9 flex-auto justify-center rounded-sm px-1.5 text-center leading-tight",
            elegida ? "bg-card font-semibold shadow-sm" : "text-muted-foreground hover:text-foreground font-medium",
          )
        }
      />
      <ul id={id} hidden={!abierto} className="mt-2.5">
        {abierto &&
          grupo.tipos.map((tipo) => (
            <li key={tipo.tipo} className="flex min-h-11 items-center gap-3">
              <span className="text-tf-body flex-1 text-pretty">{tipo.label}</span>
              <Select
                value={salidaDe(prefs, tipo)}
                onValueChange={(elegida) => onGuardar(cambiosHacia(prefs, tipo, elegida as Salida))}
              >
                <SelectTrigger aria-label={tipo.label} className="w-34 flex-none">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {SALIDAS.filter(({ valor }) => salidasDe(tipo).includes(valor)).map(({ valor, texto }) => (
                    <SelectItem key={valor} value={valor}>
                      {texto}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </li>
          ))}
      </ul>
    </li>
  );
}

export function LoDemas({ prefs, onGuardar }: Props) {
  const grupos = gruposDe(prefs);
  return (
    <Panel>
      <PanelTitle as="h2" title="Lo demás" />
      {grupos.length === 0 ? (
        <PanelEmpty
          size="sm"
          title="No hay más avisos que elegir"
          hint="Cuando haya un tipo de aviso nuevo, aparecerá aquí."
        />
      ) : (
        <ul className="divide-divider divide-y">
          {grupos.map((grupo) => (
            <GrupoDeAvisos key={grupo.nombre} grupo={grupo} prefs={prefs} onGuardar={onGuardar} />
          ))}
        </ul>
      )}
    </Panel>
  );
}

/** El envío a Slack, Teams u otro sistema: es del equipo, y aquí solo se retira la parte de cada uno. */
export function EnviosDelEquipo({ prefs, onGuardar }: Props) {
  const tipos = (prefs.tipos ?? []).filter((tipo) => tipo.canales.some((c) => c.canal === "webhook"));
  if (tipos.length === 0) return null;
  return (
    <Panel>
      <PanelTitle as="h2" title="Envíos de tu organización" />
      <p className="text-tf-body text-muted-foreground text-pretty">
        Si tu organización manda estos avisos a Slack, Teams u otro sistema, el envío es de todo el equipo: solo se
        detiene cuando lo apagan todas las personas a las que avisa.
      </p>
      <ul className="mt-2">
        {tipos.map((tipo) => {
          const encendido = frecuenciaDe(prefs, tipo, "webhook") !== "off";
          return (
            <li key={tipo.tipo} className="flex min-h-11 items-center justify-between gap-4">
              <span className="text-tf-body text-pretty">{tipo.label}</span>
              <Switch
                aria-label={`${tipo.label}: envío del equipo`}
                checked={encendido}
                onCheckedChange={(si) =>
                  onGuardar([
                    {
                      tipo: tipo.tipo,
                      canal: "webhook",
                      frecuencia: si ? "immediate" : "off",
                      organization_id: null,
                    },
                  ])
                }
              />
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}
