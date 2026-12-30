import { expect, it, vi } from "vitest";
import { render, waitFor } from "@testing-library/react";

vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));

import { OAuthLoginTelemetry } from "@/components/oauth-login-telemetry";
import { registrarEvento } from "@/lib/analytics";

it("registra la entrada con Google y consume la cookie efímera; una entrada normal, no", async () => {
  const { unmount } = render(<OAuthLoginTelemetry />);
  expect(registrarEvento).not.toHaveBeenCalled();
  unmount();

  document.cookie = "oauth_login=1; path=/";
  render(<OAuthLoginTelemetry />);
  await waitFor(() => expect(registrarEvento).toHaveBeenCalledWith("sesion_iniciada", { metodo: "google" }));
  expect(document.cookie).not.toContain("oauth_login=1");
});
