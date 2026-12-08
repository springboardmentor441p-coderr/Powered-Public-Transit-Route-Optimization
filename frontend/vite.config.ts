import fs from 'node:fs';
import path from 'node:path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

function getPublicAssetFiles(): string[] {
  const assetsDir = path.resolve(__dirname, 'public/assets');
  if (!fs.existsSync(assetsDir)) {
    return [];
  }
  return fs
    .readdirSync(assetsDir)
    .filter((file) => /\.(gif|png|jpe?g|webp)$/i.test(file));
}

export default defineConfig({
  plugins: [react()],
  define: {
    __PUBLIC_ASSET_FILES__: JSON.stringify(getPublicAssetFiles()),
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
});
