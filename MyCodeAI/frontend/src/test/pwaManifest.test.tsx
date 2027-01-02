// @ts-expect-error Node built-in types are not installed in devDependencies
import { readFileSync, existsSync } from "node:fs";
// @ts-expect-error Node built-in types are not installed in devDependencies
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

declare const __dirname: string;

const frontendRoot = resolve(__dirname, "../..");
const publicDir = resolve(frontendRoot, "public");

function readPngDimensions(filePath: string): { width: number; height: number } {
  const bytes: Uint8Array = readFileSync(filePath);
  const pngSig = [137, 80, 78, 71, 13, 10, 26, 10];
  expect(Array.from(bytes.slice(0, 8))).toEqual(pngSig);
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  return {
    width: view.getUint32(16, false),
    height: view.getUint32(20, false),
  };
}

describe("PWA manifest and HTML integration", () => {
  it("parses manifest.webmanifest as valid JSON with required metadata", () => {
    const manifestPath = resolve(publicDir, "manifest.webmanifest");
    expect(existsSync(manifestPath)).toBe(true);

    const manifest = JSON.parse(readFileSync(manifestPath, "utf-8"));
    expect(manifest.name).toBe("Agentra — AI Workspace");
    expect(manifest.short_name).toBe("Agentra");
    expect(manifest.start_url).toBe("/");
    expect(manifest.scope).toBe("/");
    expect(manifest.display).toBe("standalone");
    expect(manifest.background_color).toBe("#141418");
    expect(manifest.theme_color).toBe("#141418");
  });

  it("declares valid 192x192 and 512x512 PNG icons that exist on disk", () => {
    const manifest = JSON.parse(readFileSync(resolve(publicDir, "manifest.webmanifest"), "utf-8"));
    expect(Array.isArray(manifest.icons)).toBe(true);
    expect(manifest.icons).toEqual([
      { src: "/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
    ]);

    const icon192Path = resolve(publicDir, "icon-192.png");
    const icon512Path = resolve(publicDir, "icon-512.png");
    expect(existsSync(icon192Path)).toBe(true);
    expect(existsSync(icon512Path)).toBe(true);

    expect(readPngDimensions(icon192Path)).toEqual({ width: 192, height: 192 });
    expect(readPngDimensions(icon512Path)).toEqual({ width: 512, height: 512 });
  });

  it("integrates manifest link and theme-color in index.html while preserving favicon and title", () => {
    const html = readFileSync(resolve(frontendRoot, "index.html"), "utf-8");
    expect(html).toContain('<meta name="theme-color" content="#141418" />');
    expect(html).toContain('<link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials" />');
    expect(html).toContain('<link rel="icon" type="image/png" href="/agentra-logo.png" />');
    expect(html).toContain("<title>Agentra — AI Workspace</title>");
  });
});
