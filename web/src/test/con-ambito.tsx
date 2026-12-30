import type { ReactNode } from "react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { conProveedores } from "./proveedores";

/** `conProveedores` más el ámbito **real** de la URL: nuqs lee `searchParams`. */
export function conAmbito(searchParams: string, client?: Parameters<typeof conProveedores>[0]) {
  const Nuqs = withNuqsTestingAdapter({ searchParams });
  const Proveedores = conProveedores(client);
  return ({ children }: { children: ReactNode }) => (
    <Nuqs>
      <Proveedores>{children}</Proveedores>
    </Nuqs>
  );
}
