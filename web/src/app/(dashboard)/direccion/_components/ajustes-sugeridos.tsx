/** Lo que sugieren las retiradas y los descartes del Radar. El título lo pone quien lo pinta. */
import Link from "next/link";

export function AjustesSugeridos({ recomendaciones }: { recomendaciones: string[] }) {
  return (
    <>
      <ul className="mt-1 list-disc pl-5">
        {recomendaciones.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
      <Link className="text-primary hover:underline" href="/mi-perfil">
        Revisar perfil y pesos del Radar
      </Link>
    </>
  );
}
