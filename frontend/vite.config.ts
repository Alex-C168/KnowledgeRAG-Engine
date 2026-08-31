/** Vite 构建与开发服务器配置：Vue、Naive UI 自动导入、代码分包和 API 代理。 */
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import Components from "unplugin-vue-components/vite";
import { NaiveUiResolver } from "unplugin-vue-components/resolvers";

export default defineConfig({
  plugins: [
    vue(),
    Components({
      resolvers: [NaiveUiResolver()],
      dts: "src/components.d.ts",
    }),
  ],
  build: {
    // 把大型图谱和 UI 依赖拆成独立缓存块，避免主业务包过大。
    chunkSizeWarningLimit: 650,
    rollupOptions: {
      output: {
        manualChunks: {
          cytoscape: ["cytoscape"],
          naive: ["naive-ui", "@vicons/ionicons5"],
        },
      },
    },
  },
  server: {
    // 开发时浏览器只访问 5173，/api 和 /health 由 Vite 转发到 FastAPI。
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
      "/health": "http://127.0.0.1:8000",
    },
  },
});
