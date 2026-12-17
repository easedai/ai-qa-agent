import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';

// Dev: Vite serves the Astryx frontend and proxies the API to FastAPI.
// Production: `npm run build` outputs dist/, which FastAPI serves at /
// (falling back to the vanilla frontend in app/static when dist/ is absent).
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
});
