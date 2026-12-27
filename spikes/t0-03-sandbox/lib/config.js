import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export const SPIKE_ROOT = path.resolve(__dirname, '..');
export const STARTER_DIR = path.join(SPIKE_ROOT, 'starter');

// Sandbox-side hard caps from docs/api/11-internal-sandbox.md. Request limits are
// clamped with Math.min(request, SERVER_DEFAULTS).
export const SERVER_DEFAULTS = Object.freeze({
  max_body_bytes: 40 * 1024 * 1024,
  max_files: 200,
  max_source_bytes: 2 * 1024 * 1024,
  max_dist_bytes: 10 * 1024 * 1024,
  max_dist_files: 500,
  timeout_ms: 120000,
  max_assets_bytes: 20 * 1024 * 1024,
  max_assets: 30,
});

// Frozen for the spike (ADR-0003 / ADR-0005 / docs/api/11). Only these package
// names may appear in package.json dependencies or bare source imports.
export const ALLOWED_DEPENDENCIES = Object.freeze([
  'react',
  'react-dom',
  'vite',
  '@vitejs/plugin-react',
  'typescript',
  '@types/react',
  '@types/react-dom',
  '@types/node',
  'tailwindcss',
  '@tailwindcss/vite',
  'postcss',
  'autoprefixer',
  'lucide-react',
  'clsx',
]);

// The sandbox never executes package.json scripts as authored; it rewrites
// package.json to this canonical script set before running `npm run build`.
export const CANONICAL_SCRIPTS = Object.freeze({
  dev: 'vite',
  build: 'tsc -b && vite build',
  preview: 'vite preview',
});

export const VERIFY_DEFAULTS = Object.freeze({
  timeout_ms: 30000,
  screenshot_max_bytes: 1024 * 1024,
  dom_text_excerpt_max: 500,
  settle_ms: 500,
});

export function resolveConfig(overrides = {}) {
  return {
    npmCacheDir: process.env.SANDBOX_NPM_CACHE || path.join(SPIKE_ROOT, '.cache', 'npm-cache'),
    chromiumPath: process.env.SANDBOX_CHROMIUM_PATH || process.env.CHROMIUM_EXECUTABLE_PATH || null,
    tmpRoot: process.env.SANDBOX_TMP_ROOT || path.join(SPIKE_ROOT, '.tmp'),
    maxBodyBytes: positiveInt(process.env.SANDBOX_MAX_BODY_BYTES, SERVER_DEFAULTS.max_body_bytes),
    npmCommand: process.env.SANDBOX_NPM_BIN || 'npm',
    ...overrides,
  };
}

function positiveInt(value, fallback) {
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : fallback;
}
