import { defineConfig, type Plugin } from "vite";
import solidPlugin from "vite-plugin-solid";
import { resolve } from "node:path";

function cleanStaticHtml(): Plugin {
  return {
    name: "clean-static-html",
    enforce: "post",
    transformIndexHtml(html) {
      let out = html
        .replace(/<script\b[^>]*\bsrc="\/app\.js"[^>]*><\/script>/i, '<script defer src="/app.js"></script>')
        .replace(/<link\b[^>]*\bhref="\/app\.css"[^>]*>/i, '<link rel="stylesheet" href="/app.css">');
      if (!out.includes("<!--demo-banner-->")) {
        out = out.replace("<body>", "<body>\n  <!--demo-banner-->");
      }
      return out;
    },
  };
}

export default defineConfig({
  plugins: [solidPlugin(), cleanStaticHtml()],
  base: "/",
  build: {
    outDir: resolve(__dirname, "../h_ui/surfaces/web/static"),
    emptyOutDir: true,
    sourcemap: false,
    assetsInlineLimit: 0,
    cssCodeSplit: false,
    modulePreload: false,
    target: "es2022",
    rollupOptions: {
      output: {
        format: "iife",
        inlineDynamicImports: true,
        entryFileNames: "app.js",
        chunkFileNames: "app.js",
        assetFileNames: (assetInfo) => {
          if (assetInfo.names && assetInfo.names.some((n) => n.endsWith(".css"))) {
            return "app.css";
          }
          return "[name][extname]";
        },
      },
    },
  },
});
