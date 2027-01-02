"use client";

import { create } from "zustand";
import type { Plazo } from "@/lib/plazo-licitaciones";
import { getJSON, setJSON } from "@/lib/storage";
import type { ColumnasRecordadas } from "../_lib/en-plazo/estado";

const CLAVE = "columnas";

/** Vacías hasta montar la pantalla: en el servidor no se sabe cuáles son. */
export const useColumnasRecordadas = create<ColumnasRecordadas>(() => ({}));

export const cargarColumnas = () =>
  useColumnasRecordadas.setState(getJSON<ColumnasRecordadas>(CLAVE, {}), /* replace */ true);

/** Deja recordadas justo estas: lo que pide deshacer. */
export function restaurarColumnas(recordadas: ColumnasRecordadas) {
  if (recordadas === useColumnasRecordadas.getState()) return;
  useColumnasRecordadas.setState(recordadas, /* replace */ true);
  setJSON(CLAVE, recordadas);
}

/** Con `null`, las de siempre: no hay nada que recordar. */
export const recordarColumnas = (plazo: Plazo, cols: string | null) =>
  restaurarColumnas({ ...useColumnasRecordadas.getState(), [plazo]: cols ?? undefined });
