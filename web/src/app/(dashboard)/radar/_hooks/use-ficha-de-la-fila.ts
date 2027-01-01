"use client";

import * as React from "react";
import { useFichaFlotante } from "@/components/ficha/enlace-ficha";
import type { RadarConsola } from "./use-radar-consola";
import { filaActiva } from "./use-radar-teclado";

/**
 * La ficha del expediente abierta junto al Radar va con la fila activa: sin
 * esto, tras J/K o un descarte se leía un expediente mientras S y X actuaban
 * sobre otro.
 *
 * Solo la mueve quien usa la lista: recorrerla, o quitar de ella la fila que se
 * está leyendo. Si la fila cambia sola (un refetch, o «Seguir» pulsado dentro de
 * la ficha, que la saca de la bandeja), se queda la que se estaba leyendo.
 */
export function useFichaDeLaFila(consola: RadarConsola): { consola: RadarConsola; ver: string | null } {
  const [ver, setVer] = useFichaFlotante();
  const { rows, activeIndex, active, setSelected, dismiss, aplazar, toggleFollow, avisarSeguimiento } = consola;
  const idActivo = active?.id_externo;

  const seleccionar = React.useCallback(
    (siguiente: React.SetStateAction<number>) => {
      const index = typeof siguiente === "function" ? siguiente(activeIndex) : siguiente;
      setSelected(index);
      const id = rows[index]?.id_externo;
      if (ver && id && id !== ver) void setVer(id, { history: "replace" });
    },
    [activeIndex, rows, setSelected, setVer, ver],
  );

  // Descartar o seguir desde la lista puede sacar la fila de la bandeja, pero en
  // diferido (la escritura es optimista): la ficha pasa a la siguiente entonces.
  const quitada = React.useRef<string>(undefined);
  const anterior = React.useRef(idActivo);
  React.useEffect(() => {
    if (!idActivo || idActivo === anterior.current) return;
    if (ver && ver === anterior.current && ver === quitada.current) void setVer(idActivo, { history: "replace" });
    anterior.current = idActivo;
  }, [idActivo, setVer, ver]);

  // Al cargar con `?ver=` de una fila de la lista, esa es la activa.
  const cargada = React.useRef(false);
  React.useEffect(() => {
    if (cargada.current || !rows.length) return;
    cargada.current = true;
    const index = rows.findIndex((fila) => fila.id_externo === ver);
    if (index >= 0) setSelected(index);
  }, [rows, setSelected, ver]);

  // Al cerrarla, el teclado vuelve a la fila activa, que tras J/K ya no es
  // aquella desde la que se abrió. Si el foco está en otro control, se respeta; y
  // si se abrió desde la hoja del inspector, que sigue delante, vuelve a esa hoja.
  const abierta = React.useRef(false);
  React.useEffect(() => {
    const seCierra = abierta.current && !ver;
    abierta.current = Boolean(ver);
    const foco = document.activeElement;
    // En tableta la ficha es una hoja que aún se está yendo, con el foco dentro.
    const suyo =
      foco === document.body || foco?.closest('[data-slot="radar-fila-seleccion"], [data-slot="ficha-flotante"]');
    if (!seCierra || !suyo || document.querySelector('[data-slot="radar-inspector"]')) return;
    filaActiva()?.focus();
  }, [ver]);

  return {
    ver,
    consola: {
      ...consola,
      setSelected: seleccionar,
      dismiss: (tender, opciones) => {
        quitada.current = tender.id_externo;
        dismiss(tender, opciones);
      },
      aplazar: (tender, accion, dias) => {
        quitada.current = tender.id_externo;
        aplazar(tender, accion, dias);
      },
      toggleFollow: (tender) => {
        quitada.current = tender.id_externo;
        toggleFollow(tender);
      },
      avisarSeguimiento: (tender, ahoraSigue) => {
        quitada.current = tender.id_externo;
        avisarSeguimiento(tender, ahoraSigue);
      },
    },
  };
}
