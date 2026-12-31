/** Clave de un envío que se puede reintentar sin duplicarlo (`X-Idempotency-Key`). */
export function nuevaClaveIdempotencia(): string {
  // Fuera de HTTPS no hay `randomUUID`.
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}
