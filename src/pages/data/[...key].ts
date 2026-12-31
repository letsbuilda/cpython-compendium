import { env } from "cloudflare:workers";
import type { APIRoute } from "astro";

export const prerender = false;

const TYPES: Record<string, string> = {
  json: "application/json",
  jsonl: "application/jsonl",
};

// Serves the data files from the R2 bucket.
export const GET: APIRoute = async ({ params, request }) => {
  const key = params.key ?? "";
  const object = await env.DATA.get(key, {
    onlyIf: request.headers,
    range: request.headers,
  });
  if (object === null) return new Response("Not found", { status: 404 });
  const headers = new Headers();
  object.writeHttpMetadata(headers);
  const type = TYPES[key.split(".").at(-1) ?? ""];
  if (type) headers.set("content-type", type);
  headers.set("etag", object.httpEtag);
  headers.set("access-control-allow-origin", "*");
  headers.set("cache-control", "public, max-age=300");
  if (!object.body) return new Response(null, { status: 304, headers });
  return new Response(object.body, { headers });
};
