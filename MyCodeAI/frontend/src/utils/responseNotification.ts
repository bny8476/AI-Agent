export function notifyResponseReady(): boolean {
  try {
    if (typeof window === "undefined") return false;
    if (typeof Notification === "undefined") return false;
    if (Notification.permission !== "granted") return false;
    if (typeof document === "undefined" || document.hidden !== true) return false;
    if (localStorage.getItem("myai-notify-email-complete") === "false") return false;

    new Notification("Agentra", { body: "AI response ready" });
    return true;
  } catch {
    return false;
  }
}
