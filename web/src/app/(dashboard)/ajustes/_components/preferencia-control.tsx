"use client";

/**
 * El control de un aviso en un canal. Lo que se puede elegir lo dice la API por
 * tipo y canal: con dos frecuencias es encender o apagar, y un desplegable con
 * «Al momento» y «No avisar» sería un interruptor disfrazado; con tres, sí hay
 * algo que elegir.
 */

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import type { Schemas } from "@/lib/api-types";

export type Canal = Schemas["NotificationChannelOut"];
export type Frecuencia = Canal["defecto"];

const FRECUENCIAS: Record<Frecuencia, string> = {
  immediate: "Al momento",
  daily: "Resumen diario",
  off: "No avisar",
};

export function PreferenciaControl({
  nombre,
  canal,
  valor,
  onCambiar,
}: {
  /** El aviso y el canal: es todo lo que oye quien no ve la columna. */
  nombre: string;
  canal: Canal;
  valor: Frecuencia;
  onCambiar: (valor: Frecuencia) => void;
}) {
  const encendidas = canal.frecuencias.filter((f) => f !== "off");
  if (encendidas.length === 1) {
    return (
      <Switch
        aria-label={nombre}
        checked={valor !== "off"}
        onCheckedChange={(activo) => onCambiar(activo ? encendidas[0] : "off")}
      />
    );
  }
  return (
    <Select value={valor} onValueChange={(nuevo) => onCambiar(nuevo as Frecuencia)}>
      <SelectTrigger aria-label={nombre} className="w-40">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {canal.frecuencias.map((f) => (
          <SelectItem key={f} value={f}>
            {FRECUENCIAS[f]}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
