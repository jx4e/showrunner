import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// The build is committed, because `uv tool install` can't run one. Fixed file names keep its diffs small.
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: '../showrunner/ui',
    emptyOutDir: true,
    license: { fileName: 'licenses/bundled.md' },  // packages that ship no license text have theirs in public/
    chunkSizeWarningLimit: 2000,  // served from localhost
    rollupOptions: { output: {
      inlineDynamicImports: true,
      entryFileNames: 'assets/app.js', assetFileNames: 'assets/[name][extname]',
    } },
  },
});
