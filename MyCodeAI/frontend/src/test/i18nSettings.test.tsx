import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";
import { useChatTurn } from "../hooks/useChatTurn";
import { I18nProvider } from "../i18n/I18nProvider";
import { LANGUAGE_STORAGE_KEY, SUPPORTED_LANGUAGES } from "../i18n/languages";
import { useTranslation } from "../i18n/useTranslation";
import * as api from "../services/api";

describe("i18n & Settings System Language", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.lang = "en";
    vi.restoreAllMocks();
  });

  it("defaults to English, falls back on invalid stored language, and handles missing keys", () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, "Klingon");
    const { result } = renderHook(() => useTranslation(), {
      wrapper: ({ children }) => <I18nProvider>{children}</I18nProvider>,
    });

    expect(result.current.language).toBe("English");
    expect(document.documentElement.lang).toBe("en");
    expect(result.current.t("settings.language.description")).toBe(
      "Language used for the application interface."
    );
    expect(result.current.t("nonexistent.key")).toBe("nonexistent.key");
  });

  it("initializes from valid stored language and updates localStorage + html lang", () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, "Tamil");
    const { result } = renderHook(() => useTranslation(), {
      wrapper: ({ children }) => <I18nProvider>{children}</I18nProvider>,
    });

    expect(result.current.language).toBe("Tamil");
    expect(document.documentElement.lang).toBe("ta");

    act(() => {
      result.current.setLanguage("Japanese");
    });

    expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe("Japanese");
    expect(document.documentElement.lang).toBe("ja");
    expect(result.current.t("settings.title")).toBe("設定");
  });

  it("updates SettingsPage UI immediately, persists across remount, and lists all 8 languages", () => {
    const { unmount } = render(
      <I18nProvider>
        <SettingsPage userName="Alice" onClose={vi.fn()} />
      </I18nProvider>
    );

    const select = screen.getByLabelText("System Language") as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => o.value)).toEqual([...SUPPORTED_LANGUAGES]);

    fireEvent.change(select, { target: { value: "Spanish" } });
    expect(screen.getByText("Configuración")).toBeTruthy();
    expect(screen.getByText("Idioma utilizado para la interfaz de la aplicación.")).toBeTruthy();

    unmount();

    render(
      <I18nProvider>
        <SettingsPage userName="Alice" onClose={vi.fn()} />
      </I18nProvider>
    );
    expect(screen.getByText("Configuración")).toBeTruthy();
    expect(document.documentElement.lang).toBe("es");
  });

  it("does not inject System Language into AI chat prompts", async () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, "Tamil");
    const streamSpy = vi
      .spyOn(api, "sendChatMessageStream")
      .mockResolvedValue(undefined as never);

    const { result } = renderHook(() =>
      useChatTurn({
        ragMode: "off",
        ragDocumentId: null,
        ragProjectId: null,
        activeRequestIdRef: { current: 0 },
        abortControllerRef: { current: null },
        setMessages: vi.fn(),
        setChatError: vi.fn(),
        setChatStatus: vi.fn(),
      })
    );

    await act(async () => {
      await result.current.runChatTurn({
        convId: "conv-1",
        prompt: "Explain async/await",
        history: [],
      });
    });

    expect(streamSpy).toHaveBeenCalledWith(
      expect.objectContaining({ message: "Explain async/await" }),
      expect.anything(),
      expect.anything()
    );
  });
});

describe("Step 3.6.3.1 expanded Settings localization", () => {
  it("translates Settings tabs, Appearance, Notifications, and Privacy & Security across languages", () => {
    render(
      <I18nProvider>
        <SettingsPage userName="Alice" onClose={vi.fn()} />
      </I18nProvider>
    );

    const select = screen.getByLabelText("System Language") as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "Spanish" } });

    expect(screen.getByRole("button", { name: "Apariencia" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Notificaciones" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Privacidad y seguridad" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Privacidad y seguridad" }));
    expect(screen.getByText("Guardar historial de chat")).toBeTruthy();
    expect(screen.getByText("No configurado")).toBeTruthy();
  });
});
