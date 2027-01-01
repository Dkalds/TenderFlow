import { execFileSync } from "node:child_process";
import path from "node:path";

/**
 * Ejecuta Python del backend contra la misma BD que la API.
 *
 * Para lo que en producción no hace ninguna persona sino un proceso: el job de
 * reglas y el despachador de eventos, que llenan la campana, o la ingesta, que
 * cambia el plazo de un expediente. El E2E no tiene scheduler, así que sin
 * esto esas pantallas solo se podrían ver vacías. Los tests de escenario de la
 * API los lanzan igual, a mano y en el orden del cierre.
 *
 * Hereda el entorno del runner: en CI, `DATABASE_URL` y `ENV` van declaradas en
 * el job `frontend-e2e-partes` y `python` es el del paso que instaló el proyecto; en
 * local, lanzar Playwright con el `.venv` activado y la `DATABASE_URL` de la API.
 * Si el código firma algo que la API comprueba, también su `SIGNING_KEY`: sin
 * ella, en `dev` cada proceso firma con una propia.
 *
 * Devuelve la última línea que imprimió: por delante pueden ir las del log.
 */
export function enElBackend(codigo: string, ...args: string[]): string {
  try {
    const salida = execFileSync("python", ["-c", codigo, ...args], {
      cwd: path.resolve(__dirname, "..", ".."),
      encoding: "utf8",
      stdio: ["ignore", "pipe", "pipe"],
      timeout: 90_000,
    });
    return salida.trim().split("\n").at(-1) ?? "";
  } catch (error) {
    const { stderr } = error as { stderr?: string };
    throw new Error(`Python del backend falló:\n${stderr?.slice(-2000) ?? String(error)}`);
  }
}
