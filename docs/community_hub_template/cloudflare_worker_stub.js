// Bozzetto opzionale gratuito Cloudflare Worker per invio profili allowlist (spento di default).
// Richiede rate-limit KV e validazione stretta `apphub_social_v1` prima di qualsiasi scrittura.
export default {
  async fetch(request) {
    if (request.method === "GET") {
      return new Response(JSON.stringify({ ok: true, mode: "stub_disabled" }), {
        headers: { "Content-Type": "application/json" },
      });
    }
    return new Response(JSON.stringify({ ok: false, error: "worker_stub_disabled" }), {
      status: 501,
      headers: { "Content-Type": "application/json" },
    });
  },
};
