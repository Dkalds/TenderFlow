import { create } from "zustand";
import type { Plazo } from "@/lib/plazo-licitaciones";
import { getJSON, setJSON } from "@/lib/storage";

/** Las columnas que se han elegido en Licitaciones para las abiertas, las cerradas o todas, como van en la URL. */
export type ColumnasRecordadas = Readonly<Partial<Record<Plazo, string>>>;

interface DensityState {
  compact: boolean;
  toggleCompact: () => void;
  /** Los repartos que van en la cabecera de la tabla de Licitaciones. */
  repartos: boolean;
  toggleRepartos: () => void;
  columnas: ColumnasRecordadas;
  /** `null`, las de siempre: no hay nada que recordar. */
  recordarColumnas: (plazo: Plazo, cols: string | null) => void;
}

export const useDensity = create<DensityState>((set) => ({
  compact: false, // always false on server; synced from localStorage after mount via initDensity()
  toggleCompact: () =>
    set((s) => {
      const next = !s.compact;
      setJSON("density", next ? "compact" : "normal");
      return { compact: next };
    }),
  repartos: true,
  toggleRepartos: () =>
    set((s) => {
      setJSON("repartos", !s.repartos);
      return { repartos: !s.repartos };
    }),
  columnas: {},
  recordarColumnas: (plazo, cols) =>
    set((s) => {
      const columnas = { ...s.columnas, [plazo]: cols ?? undefined };
      setJSON("columnas", columnas);
      return { columnas };
    }),
}));

/** Call once in a client useEffect to sync stored preference. */
export function initDensity() {
  if (getJSON<string>("density", "normal") === "compact") {
    useDensity.setState({ compact: true });
  }
  if (!getJSON("repartos", true)) useDensity.setState({ repartos: false });
  useDensity.setState({ columnas: getJSON<ColumnasRecordadas>("columnas", {}) });
}
