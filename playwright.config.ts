import { defineConfig, devices } from '@playwright/test';

/**
 * Playwright e2e configuration.
 *
 * Feature toggle: the e2e suite is part of the `playwright` feature.
 * In CI it only runs when FEATURE_PLAYWRIGHT / the workflow input enables
 * it (see .github/workflows/ci.yml). Locally: npm run test:e2e
 */
export default defineConfig({
  testDir: './e2e',
  timeout: 30_000,
  fullyParallel: true,
  retries: process.env.CI ? 2 : 0,
  reporter: process.env.CI ? [['github'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: process.env.BASE_URL ?? 'http://127.0.0.1:8000',
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
    { name: 'mobile-chrome', use: { ...devices['Pixel 7'] } },
  ],
  webServer: process.env.BASE_URL
    ? undefined
    : {
        command: 'python -m uvicorn app.main:app --port 8000',
        url: 'http://127.0.0.1:8000/api/health',
        reuseExistingServer: !process.env.CI,
        timeout: 60_000,
      },
});
