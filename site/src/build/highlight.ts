// Syntax highlighting at build time: highlight.js turns each <pre><code class="language-x">
// block into class-tagged spans, and style.css colours them. No script ships for it and nothing
// is fetched, so the CSP (script-src 'self', style-src 'self') stays as it is.
import hljs from "highlight.js/lib/core";
import bash from "highlight.js/lib/languages/bash";
import javascript from "highlight.js/lib/languages/javascript";
import json from "highlight.js/lib/languages/json";
import python from "highlight.js/lib/languages/python";
import rust from "highlight.js/lib/languages/rust";
import swift from "highlight.js/lib/languages/swift";

const REGISTERED = { bash, javascript, json, python, rust, swift };
export const LANGUAGES = Object.keys(REGISTERED) as (keyof typeof REGISTERED)[];
for (const [name, lang] of Object.entries(REGISTERED)) hljs.registerLanguage(name, lang);

const BLOCK = /<code class="language-([\w-]+)">([\s\S]*?)<\/code>/g;

export function decodeEntities(s: string): string {
  return s
    .replaceAll("&lt;", "<")
    .replaceAll("&gt;", ">")
    .replaceAll("&quot;", '"')
    .replaceAll("&#39;", "'")
    .replaceAll("&amp;", "&");
}

export function highlightHtml(page: string): string {
  return page.replace(BLOCK, (_, lang: string, body: string) => {
    if (!hljs.getLanguage(lang))
      throw new Error(`no highlighter for language-${lang}: add it in src/build/highlight.ts`);
    const { value } = hljs.highlight(decodeEntities(body), { language: lang, ignoreIllegals: true });
    return `<code class="hljs language-${lang}">${value}</code>`;
  });
}
