// The tonalkit docs (tonalkit.tech/docs): Astro + Starlight, static output only. build.ts builds
// them into dist/docs (docs.ts); the landing page and the demo are not Astro's. The docs get their
// own CSP: the inline scripts and style attributes Starlight emits are hashed into a /docs/* block
// of dist/_headers at build time (src/docs/csp.ts), so nothing else inline can run.

import { fileURLToPath } from "node:url";
import starlight from "@astrojs/starlight";
import { defineConfig } from "astro/config";

export default defineConfig({
  site: "https://tonalkit.tech",
  base: "/docs",
  trailingSlash: "ignore",
  build: { format: "directory", inlineStylesheets: "never" },
  // The quickstart shows crates/tonalkit/examples/grade_word.rs itself (a ?raw import).
  vite: { server: { fs: { allow: [fileURLToPath(new URL("../..", import.meta.url))] } } },
  integrations: [
    starlight({
      title: "tonalkit",
      description: "Lexical tone assessment from a short recording, on-device. Rust, Swift, Python, WebAssembly.",
      customCss: ["./src/styles/tonalkit.css"],
      social: [{ icon: "github", label: "GitHub", href: "https://github.com/djt358/tonalkit" }],
      editLink: { baseUrl: "https://github.com/djt358/tonalkit/edit/main/site/docs/" },
      lastUpdated: false,
      sidebar: [
        { label: "Start here", items: [{ label: "Overview", link: "/" }, "quickstart", "status"] },
        { label: "Guides", items: [{ autogenerate: { directory: "guides" } }] },
        { label: "Bindings", items: [{ autogenerate: { directory: "bindings" } }] },
        { label: "Reference", items: [{ autogenerate: { directory: "reference" } }] },
      ],
    }),
  ],
});
