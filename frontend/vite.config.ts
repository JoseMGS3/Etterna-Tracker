import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  clearScreen: false,
  server: {
    host: "127.0.0.1",
    port: 1420,
    strictPort: true,
    // Cargo manages this tree; watching its transient Windows executables
    // can crash Vite with EBUSY while the Tauri backend is compiling.
    watch: { ignored: ["**/src-tauri/**"] },
  },
  build: { target: "es2022" },
});
