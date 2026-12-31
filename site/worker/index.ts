const TYPES: Record<string, string> = {
  json: "application/json",
  jsonl: "application/jsonl",
};

interface Env {
  DATA: R2Bucket;
}

export default {
  async fetch(request, env) {
    const key = decodeURIComponent(
      new URL(request.url).pathname.slice("/data/".length),
    );
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("Method not allowed", { status: 405 });
    }
    const object = await env.DATA.get(key, {
      onlyIf: request.headers,
      range: request.headers,
    });
    if (object === null) return new Response("Not found", { status: 404 });
    const headers = new Headers();
    object.writeHttpMetadata(headers);
    if (!headers.has("content-type")) {
      const type = TYPES[key.split(".").at(-1) ?? ""];
      if (type) headers.set("content-type", type);
    }
    headers.set("etag", object.httpEtag);
    headers.set("access-control-allow-origin", "*");
    headers.set("cache-control", "public, max-age=300");
    if (!("body" in object))
      return new Response(null, { status: 304, headers });
    return new Response(request.method === "HEAD" ? null : object.body, {
      headers,
    });
  },
} satisfies ExportedHandler<Env>;
