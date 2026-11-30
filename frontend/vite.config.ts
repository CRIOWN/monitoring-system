import { defineConfig, loadEnv } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  return {
    plugins: [vue()],
    server: {
      port: 5173,
      strictPort: true,
      proxy: {
        "/api": {
          target: env.AGENT_PROXY_TARGET || "http://127.0.0.1:8088",
          changeOrigin: true,
        },
      },
    },
    preview: {
      port: 4173,
      strictPort: true,
      proxy: {
        "/api": {
          target: env.AGENT_PROXY_TARGET || "http://127.0.0.1:8088",
          changeOrigin: true,
        },
      },
    },
    build: {
      rollupOptions: {
        output: {
          manualChunks: {
            "element-plus": ["element-plus"],
            "vue-vendor": ["vue", "vue-router"],
          },
        },
      },
    },
  };
});
