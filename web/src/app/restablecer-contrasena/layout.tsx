import type { Metadata } from "next";
import { FondoParticulas } from "@/app/(publico)/_components/fondo-particulas";
import { MarcoPuerta } from "@/app/(publico)/_components/marco-puerta";
import { SuperficiePrivada } from "@/components/layout/superficie-privada";

export const metadata: Metadata = {
  title: "Restablecer contraseña",
  robots: { index: false, follow: false },
};

/** Providers, `Toaster` y nonce: la pila común de `SuperficiePrivada`. */
export default function PasswordResetLayout({ children }: { children: React.ReactNode }) {
  return (
    <SuperficiePrivada>
      <MarcoPuerta fondo={<FondoParticulas />}>{children}</MarcoPuerta>
    </SuperficiePrivada>
  );
}
