import { defineConfig } from '@playwright/test';

// Dedicated isolated E2E port/dirs; never reuse a running production-data server.
const PORT = Number(process.env.QL_E2E_PORT || 8796);
const DATA_DIR = process.env.QL_E2E_DATA_DIR || `/tmp/ql_e2e_${PORT}_data`;
const ARTIFACTS_DIR = process.env.QL_E2E_ARTIFACTS_DIR || `/tmp/ql_e2e_${PORT}_artifacts`;

export default defineConfig({
  testDir: './e2e',
  testMatch: /.*\.spec\.ts/,
  timeout: 45000,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: process.env.QL_E2E_BASE_URL || `http://127.0.0.1:${PORT}`,
    viewport: { width: 1440, height: 900 },
    launchOptions: { channel: 'chrome', args: ['--no-proxy-server'] },
    screenshot: 'only-on-failure',
    trace: 'off',
  },
  webServer: process.env.QL_E2E_BASE_URL
    ? undefined
    : {
        command: `rm -rf ${DATA_DIR} ${ARTIFACTS_DIR} && cd .. && QUANTLAB_DATA_DIR=${DATA_DIR} QUANTLAB_ARTIFACTS_DIR=${ARTIFACTS_DIR} uv run quantlab web --demo --port ${PORT}`,
        url: `http://127.0.0.1:${PORT}/healthz`,
        reuseExistingServer: false,
        timeout: 60000,
      },
});
