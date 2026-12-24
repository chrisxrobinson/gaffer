import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const app = "http://localhost:8090";
export default defineConfig({ plugins: [react()], server: { proxy: { "/api": app, "/login": app, "/logout": app } } });
