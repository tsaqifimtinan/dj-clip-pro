import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { DEMO_SETS } from './src/demo/sets.ts'

const BACKEND_PORT = process.env.BACKEND_PORT || process.env.PORT || '27889';
const FRONTEND_PORT = parseInt(process.env.FRONTEND_PORT || process.env.VITE_PORT || '27888', 10);

// Link-preview tags for the demo build only; title and description live in index.html. Crawlers need an absolute image
// URL: Vercel provides the production domain at build time, and a local build falls back to a relative path.
const site = process.env.VERCEL_PROJECT_PRODUCTION_URL;
const demoSeo: Plugin = {
  name: 'demo-seo',
  transformIndexHtml: () => Object.entries({
    'og:type': 'website',
    'og:title': 'DJ Clip Pro | Interactive demo',
    'og:description': 'Pick a DJ set and see the drops, build-ups and peaks DJ Clip Pro finds in it.',
    'og:image': `${site ? `https://${site}` : ''}/demo/${DEMO_SETS[0].id}/poster.jpg`,
    'twitter:card': 'summary_large_image',
  }).map(([key, content]) => ({
    tag: 'meta', attrs: { [key.startsWith('og:') ? 'property' : 'name']: key, content }, injectTo: 'head' as const,
  })),
};

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), process.env.VITE_DEMO === '1' && demoSeo],
  server: {
    port: FRONTEND_PORT,
    strictPort: false, // Automatically tries next port if 27888 is busy
    watch: {
      ignored: ['**/dist_app/**', '**/dist_installer/**', '**/build/**', '**/venv/**']
    },
    proxy: {
      '/api': {
        target: `http://127.0.0.1:${BACKEND_PORT}`,
        changeOrigin: true,
        configure: (proxy) => {
          proxy.on('error', (_err, _req, res: any) => {
            if (res && !res.headersSent && typeof res.writeHead === 'function') {
              res.writeHead(503, { 'Content-Type': 'application/json' });
              res.end(JSON.stringify({
                error: `Backend API server on port ${BACKEND_PORT} is not running. Start the backend with \`npm run dev\` or \`start.bat\`.`,
                status: 503
              }));
            }
          });
        }
      },
      '/docs': {
        target: `http://127.0.0.1:${BACKEND_PORT}`,
        changeOrigin: true,
      },
      '/redoc': {
        target: `http://127.0.0.1:${BACKEND_PORT}`,
        changeOrigin: true,
      },
      '/openapi.json': {
        target: `http://127.0.0.1:${BACKEND_PORT}`,
        changeOrigin: true,
      },
    }
  }
})

