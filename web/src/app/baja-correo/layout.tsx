import type { Metadata } from "next";
import { FondoParticulas } from "@/app/(publico)/_components/fondo-particulas";
import { MarcoPuerta } from "@/app/(publico)/_components/marco-puerta";
import { SuperficiePrivada } from "@/components/layout/superficie-privada";

export const metadata: Metadata = {
  title: "Dejar de recibir un correo",
  robots: { index: false, follow: false },
};

/** Providers, `Toaster` y nonce: la pila común de `SuperficiePrivada`, como `/verificar-correo`. */
export default function BajaCorreoLayout({ children }: { children: React.ReactNode }) {
  return (
    <SuperficiePrivada>
      <MarcoPuerta fondo={<FondoParticulas />}>{children}</MarcoPuerta>
    </SuperficiePrivada>
  );
}
