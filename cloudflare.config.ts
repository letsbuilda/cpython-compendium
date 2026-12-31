import { bindings, defineConfig } from "cf/config";

export default defineConfig({
  worker: {
    name: "cpython-compendium",
    compatibilityDate: "2026-10-01",
    previewUrls: true,
    assets: {
      notFoundHandling: "404-page",
      // Without this a browser opening a data file gets the 404 page: the files
      // layer answers page navigations before the Worker sees them.
      runWorkerFirst: ["/data/*"],
    },
    domains: ["cpython-compendium.letsbuilda.dev"],
    env: {
      // Previews bind the same bucket as production: the Worker only reads it.
      DATA: bindings.r2({ name: "cpython-compendium" }),
    },
  },
});
