import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { fetchSystemStatus } from "../services/systemStatus";
import { SettingsPage } from "../components/Settings/SettingsPage";

describe("systemStatus service", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("returns ok and ready when both endpoints succeed", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/health")) {
        return Promise.resolve(new Response(JSON.stringify({ status: "ok", app_name: "SecretApp" }), { status: 200 }));
      }
      return Promise.resolve(new Response(JSON.stringify({ status: "ready", degraded: false }), { status: 200 }));
    });
    const res = await fetchSystemStatus();
    expect(res.liveness).toBe("ok");
    expect(res.readiness).toBe("ready");
  });

  it("returns degraded when /api/ready reports degraded=true", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/health")) {
        return Promise.resolve(new Response(JSON.stringify({ status: "ok" }), { status: 200 }));
      }
      return Promise.resolve(new Response(JSON.stringify({ status: "ready", degraded: true }), { status: 200 }));
    });
    const res = await fetchSystemStatus();
    expect(res.liveness).toBe("ok");
    expect(res.readiness).toBe("degraded");
  });

  it("returns not_ready when /api/ready returns HTTP 503", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/health")) {
        return Promise.resolve(new Response(JSON.stringify({ status: "ok" }), { status: 200 }));
      }
      return Promise.resolve(new Response(JSON.stringify({ status: "not_ready" }), { status: 503 }));
    });
    const res = await fetchSystemStatus();
    expect(res.liveness).toBe("ok");
    expect(res.readiness).toBe("not_ready");
  });

  it("handles partial failure, network errors, malformed JSON, and unexpected schemas safely", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/health")) {
        return Promise.reject(new Error("ECONNREFUSED 127.0.0.1:8000"));
      }
      return Promise.resolve(new Response("not-json", { status: 200 }));
    });
    const res = await fetchSystemStatus();
    expect(res.liveness).toBe("unavailable");
    expect(res.readiness).toBe("unavailable");

    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ unexpected: 123 }), { status: 200 }),
    );
    const badSchema = await fetchSystemStatus();
    expect(badSchema.liveness).toBe("unavailable");
    expect(badSchema.readiness).toBe("unavailable");
  });
});

describe("SettingsPage System Status card", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("prevents duplicate concurrent refreshes, allows manual retry, and never renders raw secrets/errors", async () => {
    let resolveHealth!: (r: Response) => void;
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/health")) {
        return new Promise<Response>((resolve) => {
          resolveHealth = resolve;
        });
      }
      return Promise.resolve(new Response(JSON.stringify({ status: "ready", degraded: false }), { status: 200 }));
    });

    render(<SettingsPage onClose={vi.fn()} userName="Tester" />);
    fireEvent.click(screen.getByRole("button", { name: "Appearance" }));
    const refreshBtn = screen.getByRole("button", { name: /Refresh system status/i });
    expect(screen.getByText(/Not checked yet/i)).toBeInTheDocument();

    fireEvent.click(refreshBtn);
    expect(refreshBtn).toBeDisabled();
    fireEvent.click(refreshBtn);
    expect(fetchSpy).toHaveBeenCalledTimes(2); // 1 health + 1 ready

    resolveHealth(new Response(JSON.stringify({ status: "ok", app_name: "INTERNAL_SECRET" }), { status: 200 }));
    await waitFor(() => {
      expect(refreshBtn).not.toBeDisabled();
    });
    expect(screen.getByText("ok")).toBeInTheDocument();
    expect(screen.getByText("ready")).toBeInTheDocument();
    expect(screen.queryByText(/INTERNAL_SECRET/)).not.toBeInTheDocument();
  });
});
