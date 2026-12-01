import { defineConfig } from 'astro/config';
import react from '@astrojs/react';

export default defineConfig({
  output: 'static',
  integrations: [react()],
  build: {
    inlineStylesheets: 'never',
  },
  vite: {
    build: {
      // The site CSP allows same-origin script files.
      assetsInlineLimit: 0,
      sourcemap: false,
    },
  },
});
