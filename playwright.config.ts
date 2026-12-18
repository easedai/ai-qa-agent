import { defineConfig, devices } from '@playwright/test';

/**
 * Playwright e2e configuration — environment-driven, no hard-coding.
 *
 * Environments (same suite, different target):
 *   TEST_ENV=local      (default; starts the FastAPI app for you)
 *   TEST_ENV=staging    STAGING_BASE_URL=https://staging.example.com
 *   TEST_ENV=production PRODUCTION_BASE_URL=https://example.com
 *   BASE_URL=https://any.example.com   (explicit override, wins over TEST_ENV)
 *
 * Tags: npx playwright test --grep @smoke | @regression | @agent | @ui
 * Feature toggle: in CI the suite runs only when FEATURE_PLAYWRIGHT /
 * the workflow input enables it (see .github/workflows/ci.yml).
 * Standards: docs/TESTING_STANDARDS.md
 */
const environments: Record<string, string> = {
  local: 'http://127.0.0.1:8000',
  staging: process.env.STAGING_BASE_URL ?? '',
  production: process.env.PRODUCTION_BASE_URL ?? '',
};
const testEnv = process.env.TEST_ENV ?? 'local';
const baseURL = process.env.BASE_URL ?? environments[testEnv];
const isLocal = testEnv === 'local' && !process.env.BASE_URL;

export default defineConfig({
  testDir: './e2e',
  timeout: 30_000,
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? 2 : undefined,
  reporter: process.env.CI ? [['github'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL,
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
    { name: 'mobile-chrome', use: { ...devices['Pixel 7'] } },
  ],
  webServer: isLocal
    ? {
        command: 'python -m uvicorn app.main:app --port 8000',
        url: 'http://127.0.0.1:8000/api/health',
        // Isolated DB: toggle/profile changes in e2e must not touch the
        // developer's data/ai_qa_agent.db (persisted toggles, ADR-0020).
        env: { ...process.env, QA_AGENT_DB_PATH: 'data/e2e-test.db' },
        reuseExistingServer: false,
        timeout: 60_000,
      }
    : undefined,
});
