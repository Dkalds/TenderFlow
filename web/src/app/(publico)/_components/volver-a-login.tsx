import Link from "next/link";
import { ArrowLeft } from "lucide-react";

/** La salida al login de las dos pantallas a las que se llega desde un correo. Aparte de `puerta.tsx`, que carga `/login`. */
export function VolverALogin() {
  return (
    <Link
      href="/login"
      className="text-muted-foreground hover:text-foreground focus-visible:ring-ring -my-1.5 inline-flex items-center gap-2 rounded-sm py-1.5 text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:outline-none"
    >
      <ArrowLeft className="h-4 w-4" aria-hidden="true" />
      Volver a iniciar sesión
    </Link>
  );
}
