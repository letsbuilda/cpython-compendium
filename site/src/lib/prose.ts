export type Block =
  | { code: true; text: string }
  | { code: false; html: string };

const escapeHtml = (text: string) =>
  text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");

/** Split a docstring into paragraphs, keeping indented and doctest blocks as written. */
export const prose = (text: string): Block[] =>
  text
    .split(/\n\s*\n/)
    .filter((block) => block.trim())
    .map((block) => {
      const lines = block.split("\n");
      if (lines.some((line) => /^(>>>| {4}|\t)/.test(line))) {
        return { code: true, text: block };
      }
      const joined = escapeHtml(lines.map((line) => line.trim()).join(" "));
      return {
        code: false,
        html: joined.replace(/``(.+?)``/g, "<code>$1</code>"),
      };
    });
