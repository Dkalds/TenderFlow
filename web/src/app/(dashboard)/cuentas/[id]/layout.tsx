import type { Metadata } from "next";

/**
 * Título inicial de la ficha, con su número. El nombre exigiría aquí una llamada
 * autenticada desde el servidor: lo pone la página en cuanto lo tiene
 * (`useTituloPestana`).
 */
export async function generateMetadata({ params }: { params: Promise<{ id: string }> }): Promise<Metadata> {
  const { id } = await params;
  return { title: `Cuenta ${decodeURIComponent(id)}` };
}

export default function CuentaLayout({ children }: { children: React.ReactNode }) {
  return children;
}
