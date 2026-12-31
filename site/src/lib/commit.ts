import { execFileSync } from "node:child_process";

const fromGit = () => {
  try {
    return execFileSync("git", ["rev-parse", "HEAD"], {
      encoding: "utf8",
    }).trim();
  } catch {
    return "";
  }
};

// Workers Builds names the commit it is building; a local build asks git.
export const commit = process.env.WORKERS_CI_COMMIT_SHA || fromGit();
export const REPOSITORY_URL =
  "https://github.com/letsbuilda/cpython-compendium";
