import { CONTENIDO } from "../_content/landing";
import { CATEGORIAS_LANDING, FABRICANTES_LANDING } from "../_content/landing-familias";

/** Lo que entra en el corpus, dicho por su nombre: los fabricantes en grande y las categorías debajo. */
export function MuroFamilias() {
  return (
    <div>
      <h3 className="text-muted-foreground text-sm font-medium">Fabricantes</h3>
      <ul className="font-display mt-3 flex flex-wrap gap-x-5 gap-y-1 text-2xl leading-tight font-semibold tracking-[-0.02em] sm:text-3xl">
        {FABRICANTES_LANDING.map((nombre) => (
          <li key={nombre}>{nombre}</li>
        ))}
      </ul>
      <h3 className="text-muted-foreground mt-8 text-sm font-medium">Categorías de TI</h3>
      <ul className="text-primary mt-3 flex flex-wrap gap-x-5 gap-y-1.5 text-base font-medium">
        {CATEGORIAS_LANDING.map((nombre) => (
          <li key={nombre}>{nombre}</li>
        ))}
      </ul>
      <p className="text-muted-foreground border-divider mt-8 max-w-[62ch] border-t pt-5 text-sm leading-relaxed">
        {CONTENIDO.familiasTitulo}
      </p>
    </div>
  );
}
