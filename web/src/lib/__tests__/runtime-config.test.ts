import { afterEach, describe, expect, it, vi } from "vitest";

import { getGrafanaUrl } from "../runtime-config";

describe("getGrafanaUrl", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it.each([
    ["", null],
    ["   ", null],
    ["https://grafana.example.com", "https://grafana.example.com"],
  ])("con la variable a %j da %j", (valor, url) => {
    vi.stubEnv("NEXT_PUBLIC_GRAFANA_URL", valor);
    expect(getGrafanaUrl()).toBe(url);
  });
});
