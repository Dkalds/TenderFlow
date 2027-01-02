import type { ReactElement } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { PursuitCommentsThread } from "@/components/pursuits/pursuit-comments";
import { PursuitCommentsButton } from "@/components/pursuits/pursuit-comments-button";
import type { PursuitComment } from "@/hooks/use-pursuit-comments";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";

const h = vi.hoisted(() => ({
  hilo: {} as { data?: unknown; error?: Error },
  publicar: vi.fn(),
  borrar: vi.fn(),
  refetch: vi.fn(),
  puedeEscribir: true,
}));

vi.mock("@/hooks/use-organization", () => ({ usePuedeEscribir: () => h.puedeEscribir }));
vi.mock("@/hooks/use-pursuit-comments", () => ({
  usePursuitComments: () => ({ ...h.hilo, isSuccess: !h.hilo.error, refetch: h.refetch }),
  useAddPursuitComment: () => ({ mutateAsync: h.publicar, isPending: false }),
  useDeletePursuitComment: () => ({ mutateAsync: h.borrar, isPending: false }),
}));
// Quien mira el hilo es el usuario 5: sus comentarios llevan la marca «Tú».
vi.mock("@/lib/auth", () => ({ useSession: () => ({ user: { user_id: 5 } }) }));

const COMENTARIO: PursuitComment = {
  id: 1,
  pursuit_id: 1,
  organization_id: 1,
  author_user_id: 5,
  author_name: "Ana Gómez",
  body: "Primer comentario",
  created_at: "2026-09-01T10:00:00Z",
  can_delete: true,
};
const PURSUIT = { ...respuestaDeContrato("/api/v1/pursuits/{pursuit_id}"), tender_title: "Servicio TI" };

function conComentarios(items: PursuitComment[], total = items.length) {
  h.hilo = { data: { items, total } };
}
const montar = (ui: ReactElement = <PursuitCommentsThread pursuitId={1} />) =>
  render(ui, { wrapper: conProveedores() });
const composer = () => screen.getByLabelText("Escribe un comentario para el equipo");
const pulsar = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  vi.resetAllMocks();
  h.puedeEscribir = true;
  conComentarios([]);
});

describe("PursuitCommentsThread", () => {
  it("shows the empty state when the thread has no comments", () => {
    montar();
    expect(screen.getByRole("status")).toHaveTextContent("Todavía no hay comentarios");
  });

  it("lists comments with their author, marks mine and only offers delete when allowed", () => {
    conComentarios([
      COMENTARIO,
      { ...COMENTARIO, id: 2, author_user_id: 9, author_name: "Luis", can_delete: false },
      { ...COMENTARIO, id: 3, author_user_id: null, author_name: null, can_delete: false },
    ]);
    montar();

    for (const autor of ["Ana Gómez", "Luis", "Antiguo miembro"]) {
      expect(screen.getByText(autor)).toBeInTheDocument();
    }
    expect(screen.getAllByText("Tú")).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Borrar comentario" })).toHaveLength(1);
  });

  it("lets a viewer read the thread, without writing in it or deleting what they wrote as a member", () => {
    h.puedeEscribir = false;
    conComentarios([{ ...COMENTARIO, can_delete: true }]);
    montar();
    expect(screen.getByText("Primer comentario")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("button", { name: "Borrar comentario" })).toBeNull();
  });

  it("says how many comments are not shown when the thread is longer than the page", () => {
    conComentarios([COMENTARIO], 5);
    montar();
    expect(screen.getByText(/más recientes de 5/)).toBeInTheDocument();
  });

  it("offers a retry when the thread cannot be loaded", () => {
    h.hilo = { error: new Error("sin red") };
    montar();
    pulsar(/Reintentar/);
    expect(h.refetch).toHaveBeenCalledTimes(1);
  });

  it("publishes the trimmed draft with an idempotency key and clears the box", async () => {
    montar();
    expect(screen.getByRole("button", { name: /Publicar/ })).toBeDisabled();

    fireEvent.change(composer(), { target: { value: "  Vamos a por ella  " } });
    pulsar(/Publicar/);

    await vi.waitFor(() => expect(composer()).toHaveValue(""));
    expect(h.publicar.mock.calls).toEqual([[{ body: "Vamos a por ella", idempotencyKey: expect.any(String) }]]);
  });

  it("sends with Ctrl+Enter and keeps the draft and its key when the send fails", async () => {
    h.publicar.mockRejectedValueOnce(new Error("sin red"));
    montar();

    fireEvent.change(composer(), { target: { value: "hola" } });
    fireEvent.keyDown(composer(), { key: "Enter", ctrlKey: true });
    await vi.waitFor(() => expect(h.publicar).toHaveBeenCalledTimes(1));
    expect(composer()).toHaveValue("hola");

    fireEvent.keyDown(composer(), { key: "Enter", ctrlKey: true });
    await vi.waitFor(() => expect(h.publicar).toHaveBeenCalledTimes(2));

    // Mismo borrador, misma clave: el reintento no puede duplicar el mensaje.
    expect(h.publicar.mock.calls[1][0].idempotencyKey).toBe(h.publicar.mock.calls[0][0].idempotencyKey);
  });

  it("asks for confirmation before deleting a comment", async () => {
    conComentarios([COMENTARIO]);
    montar();

    pulsar("Borrar comentario");
    pulsar("Cancelar");
    expect(h.borrar).not.toHaveBeenCalled();

    pulsar("Borrar comentario");
    expect(h.borrar).not.toHaveBeenCalled();
    pulsar("Borrar");
    await vi.waitFor(() => expect(h.borrar).toHaveBeenCalledWith(1));
  });
});

describe("PursuitCommentsButton", () => {
  it("shows the count carried by the opportunity and opens the thread in a side panel", async () => {
    montar(<PursuitCommentsButton pursuit={{ ...PURSUIT, licitacion_id: "lic-1", comments_count: 3 }} />);
    pulsar(/3 comentarios/);

    // El panel entra por `next/dynamic`.
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Servicio TI");
    expect(dialog).toHaveTextContent("lic-1");
    expect(composer()).toBeInTheDocument();
  });

  it("invites to comment when the thread is empty", () => {
    montar(<PursuitCommentsButton pursuit={{ ...PURSUIT, comments_count: 0 }} />);
    expect(screen.getByRole("button", { name: /Comentar/ })).toBeInTheDocument();
  });
});
