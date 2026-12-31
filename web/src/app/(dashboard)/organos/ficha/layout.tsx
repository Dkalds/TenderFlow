import type { Metadata } from "next";

/** El nombre lo pone la página en cuanto lo tiene (`useTituloPestana`). */
export const metadata: Metadata = {
  title: "Ficha de un órgano",
};

export default function FichaOrganoLayout({ children }: { children: React.ReactNode }) {
  return children;
}
