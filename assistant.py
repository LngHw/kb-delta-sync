"""OptiBot: answers questions from the File Search store, using the required system prompt.

Google AI Studio's playground has no File Search tool, so the assistant is defined here:
    python assistant.py "How do I add a YouTube video?"   # one answer in the terminal
    python assistant.py --serve                            # chat page on http://127.0.0.1:8000
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from dotenv import load_dotenv
from google import genai
from google.genai import types

import vector_store as vs

SYSTEM_PROMPT = """You are OptiBot, the customer-support bot for OptiSigns.com.
• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>OptiBot (local test)</title>
<style>
  body { font: 15px/1.5 system-ui, sans-serif; background: #f3f5f7; margin: 0; }
  main { max-width: 760px; margin: 32px auto; background: #fff; border: 1px solid #dde3e8; border-radius: 10px; overflow: hidden; }
  header { background: #13806b; color: #fff; padding: 14px 20px; font-weight: 600; }
  #log { padding: 20px; min-height: 300px; }
  .q { text-align: right; margin: 0 0 12px; } .q span { background: #e6f4f1; padding: 8px 12px; border-radius: 8px; display: inline-block; }
  .a { background: #f6f7f8; border-radius: 8px; padding: 12px 14px; white-space: pre-wrap; margin-bottom: 8px; }
  .src { color: #5b6670; font-size: 13px; margin-bottom: 20px; }
  form { display: flex; gap: 8px; border-top: 1px solid #dde3e8; padding: 12px; }
  input { flex: 1; padding: 10px; border: 1px solid #c9d1d8; border-radius: 6px; font: inherit; }
  button { padding: 10px 16px; border: 0; border-radius: 6px; background: #13806b; color: #fff; font: inherit; cursor: pointer; }
</style></head>
<body><main>
<header>OptiBot &middot; answers from the uploaded help-center docs</header>
<div id="log"></div>
<form id="f"><input id="q" aria-label="Question" placeholder="Ask a question" autofocus><button>Send</button></form>
</main>
<script>
const esc = s => s.replace(/[&<>]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;"}[c]));
const link = u => `<a href="${u}" target="_blank">${u}</a>`;
const fmt = s => esc(s)
  .replace(/\\*\\*(.+?)\\*\\*/g, "<b>$1</b>")
  .replace(/^[*-] /gm, "&bull; ")
  .replace(/\\[([^\\]]+)\\]\\((https?:\\/\\/[^)\\s]+)\\)|(https?:\\/\\/[^\\s)<]+)/g, (m, text, u1, u2) => u1 ? `${text}: ${link(u1)}` : link(u2));
document.getElementById("f").onsubmit = async e => {
  e.preventDefault();
  const q = document.getElementById("q").value.trim(); if (!q) return;
  const log = document.getElementById("log");
  log.insertAdjacentHTML("beforeend", `<p class="q"><span>${esc(q)}</span></p>`);
  const r = await fetch("/ask", {method: "POST", body: JSON.stringify({question: q})}).then(r => r.json());
  log.insertAdjacentHTML("beforeend", `<div class="a">${fmt(r.answer || r.error)}</div>` +
    (r.sources && r.sources.length ? `<div class="src">Retrieved from: ${r.sources.map(esc).join(", ")}</div>` : ""));
  document.getElementById("q").value = "";
};
</script></body></html>"""


def ask(client, store_id, question, model):
    """Answer with File Search over the store. Returns (answer, names of the retrieved chunk documents)."""
    response = client.models.generate_content(
        model=model,
        contents=question,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store_id]))],
        ),
    )
    meta = response.candidates[0].grounding_metadata
    chunks = (meta.grounding_chunks or []) if meta else []
    sources = sorted({c.retrieved_context.title for c in chunks if c.retrieved_context and c.retrieved_context.title})
    return response.text, sources


def serve(client, store_id, model, port=8000):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, content_type, body):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._send(200, "text/html; charset=utf-8", PAGE.encode("utf-8"))

        def do_POST(self):
            try:
                length = min(int(self.headers.get("Content-Length", 0)), 10_000)
                question = str(json.loads(self.rfile.read(length))["question"])[:2000]
                answer, sources = ask(client, store_id, question, model)
                self._send(200, "application/json", json.dumps({"answer": answer, "sources": sources}).encode())
            except Exception as exc:
                self._send(500, "application/json", json.dumps({"error": f"Error: {exc}"}).encode())

    print(f"OptiBot chat on http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # answers contain characters a Windows console code page lacks
    load_dotenv()
    gemini = genai.Client(api_key=os.getenv("GEMINI_API_KEY") or os.getenv("API_KEY"))
    store = vs.get_or_create_store(gemini, os.getenv("STORE_NAME", "optibot-docs"), os.getenv("STORE_ID"))
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    if sys.argv[1:] == ["--serve"]:
        serve(gemini, store, model_name)
    else:
        text, retrieved = ask(gemini, store, " ".join(sys.argv[1:]) or "How do I add a YouTube video?", model_name)
        print(text, "\n\nRetrieved from:", ", ".join(retrieved))
