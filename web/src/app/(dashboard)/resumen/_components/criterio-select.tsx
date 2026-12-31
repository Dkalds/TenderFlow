import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { nombreTecnologia } from "@/lib/tecnologias";

/** Sin filtro: el `Select` no admite un valor vacío. */
const TODAS = "__todas__";

/** Un criterio de catálogo cerrado de la búsqueda inicial; `""` es «Todas». */
export function CriterioSelect({
  clave,
  valor,
  opciones,
  onCambiar,
}: {
  clave: "tecnologia" | "ccaa";
  valor: string | undefined;
  opciones: readonly string[];
  onCambiar: (clave: "tecnologia" | "ccaa", valor: string) => void;
}) {
  return (
    <Select value={valor || TODAS} onValueChange={(nuevo) => onCambiar(clave, nuevo === TODAS ? "" : nuevo)}>
      <SelectTrigger id={`criterio-${clave}`}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={TODAS}>Todas</SelectItem>
        {[...new Set(opciones)].map((opcion) => (
          <SelectItem key={opcion} value={opcion}>
            {clave === "tecnologia" ? nombreTecnologia(opcion) : opcion}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
