import { defineConfig } from '@playwright/test';

const PORT = Number(process.env.QL_E2E_PORT || 8790);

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
        command: `cd .. && QUANTLAB_DATA_DIR=/tmp/ql_e2e_nodata QUANTLAB_ARTIFACTS_DIR=/tmp/ql_e2e_noartifacts uv run quantlab web --demo --port ${PORT}`,
        url: `http://127.0.0.1:${PORT}/healthz`,
        reuseExistingServer: true,
        timeout: 60000,
      },
});
