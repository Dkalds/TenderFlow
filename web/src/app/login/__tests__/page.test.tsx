/**
 * La pantalla de acceso: qué se ofrece primero, qué se enseña cuando falla, qué
 * valida el cliente antes de pedir nada y los dos finales del alta (RFC
 * 2026-10-21-alta-con-contrasena-tras-concesion): 201 con sesión en el modo
 * abierto y 202 con «Revisa tu correo» en el cerrado.
 *
 * Los caminos que acaban en `window.location.href` los cubre `e2e/login.spec.ts`:
 * en jsdom no hay navegación que comprobar.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const { query, sesion } = vi.hoisted(() => ({
  query: { actual: "" },
  sesion: { actual: { user: null as { email: string; mfa_required?: boolean } | null, isLoading: false } },
}));

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(query.actual) }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn(), primeraVez: vi.fn() }));
vi.mock("@/lib/auth", () => ({ useSession: () => sesion.actual }));

import { FondoParticulas } from "@/app/(publico)/_components/fondo-particulas";
import { MarcoPuerta } from "@/app/(publico)/_components/marco-puerta";
import LoginPage from "@/app/login/page";
import { registrarEvento } from "@/lib/analytics";
import { apiResponde, cuerpoEnviado, escrituras, servir } from "@/test/respuesta-api";

const CORREO = "persona@example.test";
const CLAVE = "NuevaClave2026"; // pragma: allowlist secret

beforeEach(() => {
  query.actual = "";
  sesion.actual = { user: null, isLoading: false };
  window.history.replaceState({}, "", "/login");
});

function pintar(conQuery = "") {
  query.actual = conQuery;
  render(<LoginPage />);
}

/** El control por su `id`, o `null`: las dos contraseñas comparten parte de la etiqueta. */
const campo = (id: string) => document.querySelector<HTMLInputElement>(`#${id}`);
const escribir = (id: string, value: string) => fireEvent.change(campo(id)!, { target: { value } });
const pestana = (name: string) => screen.getByRole("tab", { name });
const enviar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

function entrar(correo = CORREO, clave = CLAVE) {
  escribir("email", correo);
  escribir("password", clave);
  enviar("Iniciar sesión");
}

function darseDeAlta(clave = CLAVE, confirmacion = clave) {
  fireEvent.click(pestana("Crear cuenta"));
  escribir("email", CORREO);
  escribir("password", clave);
  escribir("confirm-password", confirmacion);
  enviar("Crear cuenta");
}

describe("lo que se ofrece", () => {
  it("la puerta: titular, logo a la portada, destino del enlace de salto y fondo en movimiento", () => {
    // El logo es del marco, que monta el layout de la ruta.
    render(
      <MarcoPuerta fondo={<FondoParticulas />}>
        <LoginPage />
      </MarcoPuerta>,
    );

    expect(screen.getByRole("heading", { level: 1, name: "Entra en Outvey" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Outvey Sector público · inicio" })).toHaveAttribute("href", "/");
    expect(document.querySelector("main#main-content")).toHaveAttribute("tabindex", "-1");
    // El fondo en movimiento va en el marco, nunca detrás del formulario.
    expect(document.querySelector("header canvas")).not.toBeNull();
    expect(document.querySelector("main canvas")).toBeNull();
  });

  it("Google va antes que el formulario, y sin bandera de entorno no hay Microsoft", () => {
    // El backend responde 501 por Microsoft mientras no esté configurado. El caso
    // con la bandera puesta vive en `oauth-microsoft.test.tsx`.
    pintar();

    const google = screen.getByRole("button", { name: "Continuar con Google" });
    const email = screen.getByLabelText(/correo electrónico/i);
    expect(google.compareDocumentPosition(email) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Continuar con Microsoft" })).toBeNull();
  });

  it("el acceso es la pestaña activa, con salidas para quien olvidó la contraseña o no tiene cuenta", () => {
    pintar();

    expect(pestana("Iniciar sesión")).toHaveAttribute("aria-selected", "true");
    expect(pestana("Crear cuenta")).toHaveAttribute("aria-selected", "false");
    expect(screen.getByRole("tabpanel")).toHaveAttribute("id", "auth-panel");
    expect(screen.getByRole("tabpanel")).toHaveAttribute("aria-labelledby", "tab-login");
    expect(campo("confirm-password")).toBeNull();

    expect(screen.getByRole("link", { name: "¿Has olvidado tu contraseña?" })).toHaveAttribute(
      "href",
      "/restablecer-contrasena",
    );
    expect(screen.getByText(/para entrar hace falta el acceso concedido/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Solicita acceso para tu equipo" })).toHaveAttribute(
      "href",
      "/#solicitar-acceso",
    );
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("el alta avisa de que hace falta el acceso concedido, con enlace a pedirlo", () => {
    pintar();
    fireEvent.click(pestana("Crear cuenta"));

    expect(screen.getByRole("tabpanel")).toHaveAttribute("aria-labelledby", "tab-register");
    expect(screen.getByText(/tu correo tiene que tener el acceso concedido/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "¿Aún no lo tienes? Solicítalo" })).toHaveAttribute(
      "href",
      "/#solicitar-acceso",
    );
    // La nota del acceso no se repite debajo con el mismo enlace.
    expect(screen.queryByText(/para entrar hace falta el acceso concedido/i)).toBeNull();
  });

  it("el ojo alterna entre ocultar y mostrar la contraseña", () => {
    pintar();

    expect(screen.getByLabelText(/^contraseña/i)).toBe(campo("password"));
    expect(campo("password")).toHaveAttribute("type", "password");
    enviar("Mostrar contraseña");
    expect(campo("password")).toHaveAttribute("type", "text");
    enviar("Ocultar contraseña");
    expect(campo("password")).toHaveAttribute("type", "password");
  });
});

describe("acceso con contraseña", () => {
  it("vacío no llama a la API y enseña el error de cada campo enlazado", async () => {
    const fetchMock = apiResponde(401, {});
    pintar();
    enviar("Iniciar sesión");

    expect(await screen.findByText("Escribe un correo electrónico.")).toHaveAttribute("id", "email-error");
    expect(screen.getByText("Escribe tu contraseña.")).toHaveAttribute("id", "password-error");
    expect(campo("email")).toHaveAttribute("aria-invalid", "true");
    expect(campo("email")).toHaveAttribute("aria-describedby", "email-error");
    expect(campo("password")).toHaveAttribute("aria-describedby", "password-error");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("un correo mal formado se para en cliente", async () => {
    const fetchMock = apiResponde(401, {});
    pintar();
    entrar("no-es-un-correo");

    expect(await screen.findByText("Ese correo no parece válido.")).toBeInTheDocument();
    expect(screen.queryByText("Escribe tu contraseña.")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("manda las claves de LoginRequest y nada más; un 401 es «Credenciales incorrectas» y marca los campos", async () => {
    const fetchMock = apiResponde(401, { detail: "Unauthorized" });
    pintar();
    entrar(`  ${CORREO} `);

    expect(await screen.findByRole("alert")).toHaveTextContent("Credenciales incorrectas");
    expect(cuerpoEnviado(fetchMock)).toEqual({ email: CORREO, password: CLAVE });
    expect(campo("email")).toHaveAttribute("aria-invalid", "true");
    // Es lo que hace que el lector de pantalla anuncie el motivo al volver al campo.
    expect(campo("email")).toHaveAttribute("aria-describedby", "login-error");
    expect(campo("password")).toHaveAttribute("aria-describedby", "login-error");
    // Los campos se apagan mientras se envía: sin esto el foco se queda en el documento.
    await waitFor(() => expect(campo("password")).toHaveFocus());
  });

  it("al reintentar, el error guarda su sitio y el formulario no salta; vuelve si falla otra vez", async () => {
    let contestar: (respuesta: Response) => void = () => {};
    const rechazo = () => new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401 });
    let intentos = 0;
    servir(() => (intentos++ ? new Promise<Response>((resolve) => (contestar = resolve)) : rechazo()));
    pintar();
    entrar();
    await screen.findByRole("alert");

    enviar("Iniciar sesión");
    await waitFor(() => expect(intentos).toBe(2));
    expect(document.querySelector("#login-error")).toHaveClass("invisible");

    contestar(rechazo());
    await waitFor(() => expect(document.querySelector("#login-error")).not.toHaveClass("invisible"));
  });

  it("si el reintento entra, nada se mueve ni se reactiva hasta que llega la página", async () => {
    let intentos = 0;
    servir(() =>
      intentos++ ? { mfa_required: false } : new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401 }),
    );
    pintar();
    entrar();
    await screen.findByRole("alert");

    enviar("Iniciar sesión");
    await waitFor(() => expect(registrarEvento).toHaveBeenCalledWith("sesion_iniciada", { metodo: "password" }));
    expect(screen.getByRole("button", { name: "Entrando…" })).toBeDisabled();
    expect(document.querySelector("#login-error")).toHaveClass("invisible");
  });

  it("si la cuenta tiene segundo factor, el foco va al código", async () => {
    apiResponde(200, { mfa_required: true });
    pintar();
    entrar();
    await waitFor(() => expect(campo("mfa-code")).toHaveFocus());
  });

  it("si lo que falla es Google, el foco no salta a la contraseña", async () => {
    apiResponde(503, { detail: "caída" });
    pintar();
    enviar("Continuar con Google");

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await waitFor(() => expect(campo("password")).toBeEnabled());
    expect(campo("password")).not.toHaveFocus();
  });

  it("cualquier otro fallo de la API enseña su detalle, no un genérico", async () => {
    apiResponde(400, { detail: "Ese correo no se puede usar" });
    pintar();
    entrar();

    expect(await screen.findByRole("alert")).toHaveTextContent("Ese correo no se puede usar");
  });

  it.each([
    ["840", "Demasiados intentos fallidos. Vuelve a intentarlo dentro de 14 minutos."],
    ["61", "Demasiados intentos fallidos. Vuelve a intentarlo dentro de 2 minutos."],
    ["20", "Demasiados intentos fallidos. Vuelve a intentarlo dentro de 20 segundos."],
    [null, "Demasiados intentos fallidos. Espera unos minutos e inténtalo de nuevo."],
  ])("la pausa por intentos (Retry-After: %s) dice cuánto hay que esperar", async (espera, texto) => {
    const headers = new Headers({ "Content-Type": "application/json" });
    if (espera) headers.set("Retry-After", espera);
    const cuerpo = JSON.stringify({ detail: "Too many failed login attempts. Try again later." });
    servir(() => new Response(cuerpo, { status: 429, headers }));
    pintar();
    entrar();

    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
  });

  it("una cuenta sin activar lo explica y ofrece otro enlace, que sale repitiendo el alta", async () => {
    apiResponde(403, { detail: "email_not_verified" });
    pintar();
    entrar();

    const aviso = await screen.findByRole("alert");
    expect(aviso).toHaveTextContent("Todavía no has activado la cuenta");
    expect(campo("email")).toHaveAttribute("aria-describedby", "login-error");

    fireEvent.click(within(aviso).getByRole("button", { name: "Recibir otro enlace" }));

    expect(pestana("Crear cuenta")).toHaveAttribute("aria-selected", "true");
    expect(campo("email")).toHaveValue(CORREO);
    expect(campo("confirm-password")).not.toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("alta con correo y contraseña", () => {
  it("una contraseña fuera de política se explica junto a la pista", async () => {
    const fetchMock = apiResponde(201, {});
    pintar();
    darseDeAlta("corta");

    expect(await screen.findByText("Mínimo 10 caracteres.")).toHaveAttribute("id", "password-error");
    expect(campo("password")).toHaveAttribute("aria-describedby", "password-error password-ayuda");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("contraseñas distintas marcan la confirmación sin pedir nada", async () => {
    const fetchMock = apiResponde(201, {});
    pintar();
    darseDeAlta(CLAVE, "Zzzz999999"); // pragma: allowlist secret

    expect(await screen.findByText("Las contraseñas no coinciden")).toHaveAttribute("id", "confirm-password-error");
    expect(campo("confirm-password")).toHaveAttribute("aria-invalid", "true");
    expect(campo("confirm-password")).toHaveAttribute("aria-describedby", "confirm-password-error");
    expect(campo("password")).not.toHaveAttribute("aria-invalid");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("cambiar de modo limpia los errores de campo", async () => {
    pintar();
    fireEvent.click(pestana("Crear cuenta"));
    enviar("Crear cuenta");
    expect(await screen.findByText("Escribe un correo electrónico.")).toBeInTheDocument();

    fireEvent.click(pestana("Iniciar sesión"));

    await waitFor(() => expect(screen.queryByText("Escribe un correo electrónico.")).toBeNull());
  });

  it("con el alta cerrada (202) pide revisar el correo, no entra, y puede reenviar el enlace", async () => {
    const fetchMock = apiResponde(202, { detail: "Revisa tu correo." });
    pintar();
    darseDeAlta();

    const aviso = await screen.findByRole("status");
    expect(aviso).toHaveTextContent("Revisa tu correo");
    expect(aviso).toHaveTextContent(CORREO);
    expect(aviso).toHaveTextContent("elegirás la contraseña");
    expect(registrarEvento).not.toHaveBeenCalled();
    expect(window.location.pathname).toBe("/login");
    expect(campo("email")).toBeNull();
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/auth/register");
    expect(cuerpoEnviado(fetchMock)).toEqual({ email: CORREO, password: CLAVE });

    enviar("Volver a enviar el enlace");

    expect(await screen.findByText(/te hemos enviado otro enlace/i)).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(cuerpoEnviado(fetchMock, 1)).toEqual({ email: CORREO, password: CLAVE });
  });

  it("«Usar otro correo» vuelve al formulario con lo escrito", async () => {
    apiResponde(202, { detail: "Revisa tu correo." });
    pintar();
    darseDeAlta();
    fireEvent.click(await screen.findByRole("button", { name: "Usar otro correo" }));

    expect(campo("email")).toHaveValue(CORREO);
    expect(pestana("Crear cuenta")).toHaveAttribute("aria-selected", "true");
  });

  it("con el alta abierta (201) entra y cuenta la sesión", async () => {
    apiResponde(201, { user_id: 7, email: CORREO, display_name: null, is_admin: false, mfa_required: false });
    pintar();
    darseDeAlta();

    await waitFor(() => expect(registrarEvento).toHaveBeenCalledWith("sesion_iniciada", { metodo: "registro" }));
    expect(screen.queryByText("Revisa tu correo")).toBeNull();
  });

  it("una contraseña que la API rechaza enseña su motivo", async () => {
    apiResponde(400, { detail: "La contraseña es demasiado común." });
    pintar();
    darseDeAlta();

    expect(await screen.findByRole("alert")).toHaveTextContent("La contraseña es demasiado común.");
    expect(campo("confirm-password")).toHaveAttribute("aria-describedby", "login-error");
    expect(registrarEvento).not.toHaveBeenCalled();
  });
});

it.each([
  ["entrar", () => entrar(), "Tu cuenta ya no tiene acceso a Outvey."],
  ["darse de alta", () => darseDeAlta(), "Este correo no tiene acceso a Outvey todavía."],
])("al %s sin acceso concedido lo dice, sin el código de la API, y enlaza a pedirlo", async (_caso, gesto, texto) => {
  apiResponde(403, { detail: "access_not_granted" });
  pintar();
  gesto();

  const aviso = await screen.findByRole("alert");
  expect(aviso).toHaveTextContent(texto);
  expect(aviso).not.toHaveTextContent("access_not_granted");
  expect(within(aviso).getByRole("link", { name: "Solicita acceso" })).toHaveAttribute("href", "/#solicitar-acceso");
  await waitFor(() => expect(campo(_caso === "entrar" ? "password" : "email")).toHaveFocus());
});

describe("lo que trae la URL", () => {
  it("«?modo=registro&email=», el enlace del correo de acceso concedido, abre el alta con el correo puesto", () => {
    pintar(`modo=registro&email=${encodeURIComponent("nueva+equipo@example.test")}`);

    expect(pestana("Crear cuenta")).toHaveAttribute("aria-selected", "true");
    expect(campo("email")).toHaveValue("nueva+equipo@example.test");
    expect(campo("confirm-password")).not.toBeNull();
  });

  it("«?email=» solo prerrellena el acceso", () => {
    pintar("email=persona%40example.test");

    expect(pestana("Iniciar sesión")).toHaveAttribute("aria-selected", "true");
    expect(campo("email")).toHaveValue(CORREO);
  });

  it("«?invitacion=» avisa de que hay que entrar con el mismo correo", () => {
    pintar("invitacion=tok3n");
    expect(screen.getByRole("status")).toHaveTextContent(/mismo correo/);
  });

  it.each([
    ["email_not_allowed", "Tu cuenta no tiene acceso a Outvey"],
    ["account_other_provider", "ya tiene cuenta con otro proveedor"],
    ["access_denied", "No se dio permiso para entrar con esa cuenta. Inténtalo de nuevo o entra de otra forma."],
    ["algo_que_nadie_previo", "No se pudo completar el inicio de sesión"],
  ])("el error «%s» del callback se traduce: «%s»", (codigo, texto) => {
    pintar(`error=${codigo}`);
    expect(screen.getByRole("alert")).toHaveTextContent(texto);
  });
});

it.each([
  ["con «?invitacion=» manda ese token a aceptar", "&invitacion=tok3n", [{ token: "tok3n" }]],
  ["sin invitación no canjea nada", "", []],
])("al entrar, %s", async (_caso, conQuery, canjes) => {
  const fetchMock = apiResponde(200, { user_id: 1 });
  // jsdom no cambia de página, pero sí de ancla: es como se ve que ha navegado.
  pintar(`redirect=${encodeURIComponent("/login#dentro")}${conQuery}`);
  entrar();

  // El destino se fija después del canje: cuando se navega, ya ha terminado.
  await waitFor(() => expect(window.location.hash).toBe("#dentro"));
  expect(escrituras(fetchMock).filter(([, url]) => url.endsWith("/invitations/accept"))).toEqual(
    canjes.map((cuerpo) => ["POST", "/api/v1/organizations/invitations/accept", cuerpo]),
  );
});

describe("gate del segundo factor («?mfa=required»)", () => {
  // Con la sesión pendiente de TOTP, el formulario mandaría a repetir un login ya hecho.
  it("sustituye al formulario y no se puede verificar sin código", async () => {
    pintar("mfa=required");

    expect(await screen.findByLabelText("Código de verificación")).toBeInTheDocument();
    expect(campo("email")).toBeNull();
    expect(screen.getByRole("button", { name: /Verificar/ })).toBeDisabled();
  });

  it.each([
    [401, "Código incorrecto"],
    [429, "Demasiados intentos fallidos"],
  ])("un %i se explica: «%s»", async (status, texto) => {
    apiResponde(status, { detail: "invalid code" });
    pintar("mfa=required");

    fireEvent.change(await screen.findByLabelText("Código de verificación"), { target: { value: "000000" } });
    fireEvent.click(screen.getByRole("button", { name: /Verificar/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
    await waitFor(() => expect(campo("mfa-code")).toHaveFocus());
  });
});

describe("con la sesión ya abierta", () => {
  beforeEach(() => {
    sesion.actual = { user: { email: CORREO }, isLoading: false };
  });

  it("ofrece seguir en vez de volver a pedir la contraseña", async () => {
    pintar();

    expect(await screen.findByText(/Ya has entrado como/)).toHaveTextContent(CORREO);
    expect(screen.getByRole("link", { name: "Ir a Resumen" })).toHaveAttribute("href", "/resumen");
    expect(screen.getByRole("button", { name: "Entrar con otra cuenta" })).toBeInTheDocument();
    expect(campo("email")).toBeNull();
  });

  it("el botón lleva al destino del «?redirect=» saneado", async () => {
    pintar("redirect=%2Fradar");
    expect(await screen.findByRole("link", { name: "Continuar" })).toHaveAttribute("href", "/radar");
  });

  it.each([
    ["mientras no ha respondido", { user: null, isLoading: true }],
    // `/auth/me` no dice si el segundo factor de esta sesión ya se verificó.
    ["si la cuenta tiene segundo factor", { user: { email: CORREO, mfa_required: true }, isLoading: false }],
  ])("%s se enseña el formulario", (_caso, estado) => {
    sesion.actual = estado;
    pintar();

    expect(campo("email")).toBeInTheDocument();
    expect(screen.queryByText(/Ya has entrado como/)).toBeNull();
  });

  it("con una invitación en la URL manda el formulario: se canjea al entrar, con el mismo correo", () => {
    pintar("invitacion=tok3n");

    expect(screen.getByRole("status")).toHaveTextContent(/mismo correo/);
    expect(campo("email")).toBeInTheDocument();
  });

  it("con un error del callback manda el formulario, con su aviso", () => {
    pintar("error=email_not_allowed");

    expect(screen.getByRole("alert")).toHaveTextContent("Tu cuenta no tiene acceso a Outvey");
    expect(campo("email")).toBeInTheDocument();
    expect(screen.queryByText(/Ya has entrado como/)).toBeNull();
  });
});
