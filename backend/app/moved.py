"""D81: what the old address says once Forkcast has moved to a new host.

With FORKCAST_MOVED_TO=https://www.forkcast.si set (only on the old host), the
app answers every page with "Forkcast has moved" and does nothing else.

A kitchen belongs to a browser through a random id in localStorage, and
localStorage belongs to one address. So the page reads the id there and takes
it along: in a browser as #kitchen=<id>, which is never sent to a server; in an
app on the home screen, which keeps its own storage, as a code to copy. The new
address picks both up (frontend/src/move.ts), once FORKCAST_MOVED_HERE=1 is set
there. With neither set, nothing of the move shows or works.

While the address itself is switching hosts, www.forkcast.si still shows this
page too. It then says "back in a moment" instead of sending people in circles.
"""

import json
import os
import re

_ADDRESS = re.compile(r"https://[a-z0-9.-]+")


def target() -> str | None:
    """Where Forkcast has moved to, or None: it hasn't, or not to a plain https address."""
    to = (os.environ.get("FORKCAST_MOVED_TO") or "").rstrip("/")
    return to if _ADDRESS.fullmatch(to) else None


def here() -> bool:
    """Whether this is the new host, which people bring their kitchens to."""
    return os.environ.get("FORKCAST_MOVED_HERE") == "1"


def page(to: str) -> str:
    return _PAGE.replace("__TO__", json.dumps(to)).replace("__HOST__", to.removeprefix("https://"))


# The old app's service worker shows its saved copy when the network is slow.
# This one replaces it, throws the copies away and steps aside.
WORKER = """\
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil((async () => {
  for (const key of await caches.keys()) await caches.delete(key);
  await self.registration.unregister();
  for (const c of await self.clients.matchAll({ type: "window" })) c.navigate(c.url);
})()));
"""

_PAGE = """\
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="origin">
<title>Forkcast</title>
<style>
:root{--bg:#f6f1e8;--ink:#1e1a16;--ink-2:#5c534b;--line:#e2d9cb;--accent:#b23a24}
@media (prefers-color-scheme:dark){:root{--bg:#171411;--ink:#f1eae0;--ink-2:#cfc5b8;--line:#342e27;--accent:#ec8a6f}}
body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.5 -apple-system,system-ui,"Segoe UI",sans-serif}
main{max-width:480px;margin:0 auto;padding:15vh 24px 48px}
h1{font:500 2.2rem/1.15 Georgia,serif;margin:0 0 12px}
p,ol{color:var(--ink-2)} a{color:var(--accent)} li{margin:10px 0}
code{display:block;padding:12px;margin:8px 0;border:1px solid var(--line);border-radius:10px;overflow-wrap:anywhere;color:var(--ink)}
button{min-height:44px;padding:0 18px;border:1px solid var(--line);border-radius:10px;background:none;color:inherit;font:inherit}
</style>
</head>
<body>
<main>
<h1 id="title">Forkcast has moved</h1>
<p id="text">It now lives at <a href="https://__HOST__/">__HOST__</a>.</p>
<ol id="steps" hidden>
<li id="s1"></li>
<li id="s2"><span></span><code></code><button type="button"></button></li>
<li id="s3"></li>
</ol>
</main>
<script>
(function () {
  var to = __TO__, host = to.replace("https://", "");
  var de = /^de/i.test(navigator.language);
  var $ = function (q) { return document.querySelector(q); };
  var say = function (q, en, german) { $(q).textContent = de ? german : en; };
  if (de) document.documentElement.lang = "de";
  if (location.host === host) {
    say("#title", "Back in a moment", "Gleich wieder da");
    say("#text", "Forkcast is moving to a new server. Your data is safe; please try again later.",
      "Forkcast zieht gerade auf einen neuen Server um. Deine Daten sind sicher, versuch es später noch einmal.");
    return;
  }
  var id = null;
  try { id = localStorage.getItem("forkcast.demo.kitchen"); } catch (e) { /* private mode: nothing to take along */ }
  if (!/^[\\w-]{22}$/.test(id || "")) id = null;
  say("#title", "Forkcast has moved", "Forkcast ist umgezogen");
  var go = to + "/" + (id ? "#kitchen=" + id : "");
  var link = document.createElement("a");
  link.href = go;
  link.textContent = host;
  say("#text", "Your kitchen comes along. Forkcast now lives at ", "Deine Küche kommt mit. Forkcast findest du jetzt unter ");
  $("#text").append(link, ".");
  var app = navigator.standalone === true || matchMedia("(display-mode: standalone)").matches;
  if (!app) return location.replace(go);
  if (!id) return;
  $("#steps").hidden = false;
  say("#s1", "Copy your code first:", "Kopiere zuerst deinen Code:");
  $("#s1").append($("#s2 code"), $("#s2 button"));
  $("#s1 code").textContent = id;
  say("#s1 button", "Copy", "Kopieren");
  $("#s1 button").onclick = function () {
    navigator.clipboard.writeText(id).then(function () { say("#s1 button", "Copied", "Kopiert"); });
  };
  say("#s2 span", "Open " + host + " in your browser and put it on your home screen.",
    "Öffne " + host + " im Browser und lege es auf deinen Home-Bildschirm.");
  say("#s3", "Open the new app and paste the code on its first screen.",
    "Öffne die neue App und füge den Code auf dem ersten Bildschirm ein.");
})();
</script>
</body>
</html>
"""
