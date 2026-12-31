// @ts-check

import { execSync } from "node:child_process";
import cloudflare from "@astrojs/cloudflare";
import { defineConfig, sessionDrivers } from "astro/config";

const commit = (() => {
  try {
    return execSync("git rev-parse HEAD", { encoding: "utf-8" }).trim();
  } catch {
    return "unknown";
  }
})();

// https://docs.astro.build/en/reference/configuration-reference/
export default defineConfig({
  site: "https://cpython-compendium.letsbuilda.dev",
  adapter: cloudflare({ imageService: "passthrough" }),
  // Nothing uses sessions; this keeps the adapter from adding a KV namespace for them.
  session: { driver: sessionDrivers.lruCache() },
  // Pages are rendered inside the Workers runtime, which has no git, so the hash is set here.
  vite: {
    define: {
      "import.meta.env.GIT_COMMIT_HASH": JSON.stringify(commit),
    },
  },
});
