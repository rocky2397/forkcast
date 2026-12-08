// D81: bringing a kitchen along from Forkcast's old address.
//
// A browser keeps its kitchen's id per address, so the new address doesn't know
// it. The old one shows "Forkcast has moved" (backend/app/moved.py) and sends
// people here with #kitchen=<id>. Accepted only from there: otherwise any link
// could put someone into a stranger's kitchen, who could then read along.
import { api, hasKitchen } from "./api";
import { t } from "./i18n";

const OLD = "https://rockyyyy2397-forkcast.hf.space/";

/** Called once, before the app is drawn. */
export async function arrive(): Promise<void> {
  const id = window.location.hash.match(/^#kitchen=([\w-]{22})$/)?.[1];
  if (!id) return;
  // The id is the key to the kitchen: out of the address bar and the history.
  history.replaceState(history.state, "", window.location.pathname + window.location.search);
  if (document.referrer !== OLD) return;
  const ask = t("Bring your kitchen, meals and profile from the old address? They replace what this browser has here.");
  if (hasKitchen(id) || (hasKitchen() && !window.confirm(ask))) return;
  try {
    await api.moveKitchen(id);
  } catch {
    // Not known here, or offline: start with what this browser has.
  }
}
