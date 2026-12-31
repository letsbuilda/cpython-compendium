interface ImportMetaEnv {
  readonly GIT_COMMIT_HASH: string;
}

// The part of the R2 binding the data route uses. Declared by hand because the generated
// runtime types are global and would replace the browser's own types in the page scripts.
declare module "cloudflare:workers" {
  interface StoredObject {
    httpEtag: string;
    body?: ReadableStream;
    writeHttpMetadata(headers: Headers): void;
  }

  interface Bucket {
    get(
      key: string,
      options?: { onlyIf?: Headers; range?: Headers },
    ): Promise<StoredObject | null>;
  }

  export const env: { DATA: Bucket };
}
