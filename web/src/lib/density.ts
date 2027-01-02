import { create } from "zustand";
import { getJSON, setJSON } from "@/lib/storage";

interface DensityState {
  compact: boolean;
  toggleCompact: () => void;
  /** Los repartos que van en la cabecera de la tabla de Licitaciones. */
  repartos: boolean;
  toggleRepartos: () => void;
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
}));

/** Call once in a client useEffect to sync stored preference. */
export function initDensity() {
  if (getJSON<string>("density", "normal") === "compact") {
    useDensity.setState({ compact: true });
  }
  if (!getJSON("repartos", true)) useDensity.setState({ repartos: false });
}
