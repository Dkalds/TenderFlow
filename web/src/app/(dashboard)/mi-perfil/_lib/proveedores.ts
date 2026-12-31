const NOMBRES: Record<string, string> = { google: "Google", microsoft: "Microsoft" };

/** Cómo se llama el proveedor con el que se entra; el identificador si es uno nuevo. */
export function nombreDeProveedor(proveedor: string): string {
  return NOMBRES[proveedor] ?? proveedor;
}
