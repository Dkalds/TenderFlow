import type { Metadata } from "next";

/**
 * Título inicial del dossier, con su número. El nombre exigiría aquí una llamada
 * autenticada desde el servidor: lo pone la ficha en cuanto lo tiene
 * (`useTituloPestana`).
 */
export async function generateMetadata({ params }: { params: Promise<{ empresaId: string }> }): Promise<Metadata> {
  const { empresaId } = await params;
  return { title: `Empresa ${decodeURIComponent(empresaId)}` };
}

export default function EmpresaDossierLayout({ children }: { children: React.ReactNode }) {
  return children;
}
