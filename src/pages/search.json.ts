import type { APIRoute } from "astro";
import { symbols } from "../lib/data";

export const GET: APIRoute = () =>
  Response.json(
    symbols.map((symbol) => [symbol.name, symbol.kind, symbol.page]),
  );
