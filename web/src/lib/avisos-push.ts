/**
 * Los avisos push de este navegador: si los admite, si están puestos, y ponerlos o
 * quitarlos. Lo que se guarda en la API va en `hooks/use-avisos-push.ts`.
 */
import type { Schemas } from "@/lib/api-types";
import { getJSON, remove, setJSON } from "@/lib/storage";

export type EstadoPush =
  | "activos"
  | "apagados"
  /** La persona dijo que no: el navegador ya no vuelve a preguntar. */
  | "bloqueados"
  /** iPhone o iPad con la web en una pestaña: ahí Apple no los admite. */
  | "sin-instalar"
  | "ios-antiguo"
  | "sin-soporte";

const CLAVE = "avisos-push";

/** Quién los activó aquí. En este navegador puede entrar otra persona, y no son suyos. */
export const quienActivoPush = () => getJSON<string | null>(CLAVE, null);
export const recordarPush = (persona: string) => setJSON(CLAVE, persona);

/** El iPad se presenta como un Mac, pero un Mac no tiene pantalla táctil. */
export const esIOS = () =>
  /iPhone|iPad|iPod/.test(navigator.userAgent) ||
  (navigator.userAgent.includes("Macintosh") && navigator.maxTouchPoints > 1);

const suscripcion = async () => {
  const registro = await navigator.serviceWorker.getRegistration();
  return registro?.pushManager.getSubscription();
};

export async function estadoPush(persona: string): Promise<EstadoPush> {
  if (!("serviceWorker" in navigator && "PushManager" in window && "Notification" in window)) {
    if (!esIOS()) return "sin-soporte";
    return window.matchMedia("(display-mode: standalone)").matches ? "ios-antiguo" : "sin-instalar";
  }
  if (Notification.permission === "denied") return "bloqueados";
  return quienActivoPush() === persona && (await suscripcion()) ? "activos" : "apagados";
}

/** Suscribe este navegador y devuelve lo que necesita la API para escribirle. */
export async function suscribirPush(clavePublica: string): Promise<Schemas["DispositivoPush"]> {
  await navigator.serviceWorker.register("/sw.js", { updateViaCache: "none" });
  const { pushManager } = await navigator.serviceWorker.ready;
  const suscribir = () => pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: clavePublica });
  // Falla si ya había una con la clave anterior: se quita y se repite.
  const nueva = await suscribir().catch(async () => {
    await (await pushManager.getSubscription())?.unsubscribe();
    return suscribir();
  });
  const { endpoint, keys } = nueva.toJSON() as { endpoint: string; keys: { p256dh: string; auth: string } };
  return { endpoint, ...keys };
}

export async function quitarPush(): Promise<void> {
  remove(CLAVE);
  await (await suscripcion())?.unsubscribe();
}
