/**
 * `node --import ./scripts/typescript-5.mjs …`: en ese proceso, `typescript` es
 * TypeScript 5 (el alias `typescript-5` de package.json).
 *
 * Solo lo usan los scripts `codegen*`. `openapi-typescript` construye el cliente
 * con la API de JavaScript del compilador, que TypeScript 7 no trae. Se quita,
 * con el alias y el override, cuando admita la 7.
 */
import { registerHooks } from "node:module";

registerHooks({
  resolve: (modulo, contexto, siguiente) => siguiente(modulo === "typescript" ? "typescript-5" : modulo, contexto),
});
