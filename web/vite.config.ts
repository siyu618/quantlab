import { execSync } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

function git(cmd: string): string | null {
  try {
    return execSync(cmd, { cwd: resolve(__dirname, '..'), stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim();
  } catch {
    return null;
  }
}

const buildCommit = process.env.QUANTLAB_BUILD_COMMIT || git('git rev-parse HEAD');
const buildBranch = process.env.QUANTLAB_BUILD_BRANCH || git('git rev-parse --abbrev-ref HEAD');
const buildDirty = (() => {
  if (process.env.QUANTLAB_BUILD_COMMIT) return null;
  try {
    return execSync('git status --porcelain', { cwd: resolve(__dirname, '..'), stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim().length > 0;
  } catch {
    return null;
  }
})();
const buildTimestamp = process.env.QUANTLAB_BUILD_TIMESTAMP || new Date().toISOString();
const buildId = process.env.QUANTLAB_BUILD_ID || (buildCommit ? `${buildCommit.slice(0, 12)}-${buildTimestamp}` : 'unknown');
const buildInfo = {
  schema: 'quantlab.build_info.v1',
  commit: buildCommit,
  branch: buildBranch && buildBranch !== 'HEAD' ? buildBranch : null,
  dirty: buildDirty,
  build_timestamp: buildTimestamp,
  build_id: buildId,
  package_version: '0.1.0',
  frontend_version: '0.1.0',
};

export default defineConfig({
  plugins: [
    react(),
    {
      name: 'quantlab-build-info',
      apply: 'build',
      writeBundle(options) {
        const out = options.dir || 'dist';
        mkdirSync(out, { recursive: true });
        writeFileSync(resolve(out, 'build-info.json'), JSON.stringify(buildInfo, null, 2) + '\n');
      },
    },
  ],
  define: {
    __QUANTLAB_BUILD__: JSON.stringify(buildInfo),
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8787', changeOrigin: false },
    },
  },
  build: { outDir: 'dist', sourcemap: false, chunkSizeWarningLimit: 1500 },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    css: false,
    include: ['src/**/*.test.{ts,tsx}'],
  },
});
