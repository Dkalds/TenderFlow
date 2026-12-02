import { cn } from "@/lib/utils";

/**
 * Barras de carga de las dos listas del Radar.
 *
 * Existe porque el mismo bloque estaba copiado en `radar-lista.tsx` y en
 * `radar-proximas.tsx`, con la única diferencia del número de barras. Cada copia
 * llevaba su propio atributo de estilo en línea, y ese atributo es lo que
 * mantiene `style-src` atado a `'unsafe-inline'` (C2.8): un desvanecido
 * duplicado costaba dos, y aquí cuesta uno.
 *
 * La lista se difumina hacia abajo (un 7 % menos de opacidad por barra), para
 * que el esqueleto sugiera continuidad en vez de un bloque plano. Las opacidades
 * van como clases literales, una por posición, y no en `style`: el esqueleto
 * llega en el HTML del servidor y una CSP sin `'unsafe-inline'` bloquea ese
 * atributo (C2.8). Más barras que filas aquí no compila.
 */
const DESVANECIDO = [
  "opacity-100",
  "opacity-[.93]",
  "opacity-[.86]",
  "opacity-[.79]",
  "opacity-[.72]",
  "opacity-[.65]",
  "opacity-[.58]",
  "opacity-[.51]",
  "opacity-[.44]",
] as const;

export function RadarEsqueleto({ barras }: { barras: 5 | 9 }) {
  return (
    <div className="flex flex-col gap-2.5 p-3.5">
      {DESVANECIDO.slice(0, barras).map((opacidad) => (
        <span key={opacidad} className={cn("tf-shimmer block h-11 rounded-md", opacidad)} />
      ))}
    </div>
  );
}
