import { test as base, expect } from '@playwright/test';
import { AgentPage } from './pages/AgentPage';

/**
 * Shared fixtures: specs receive page objects ready to use, so setup
 * lives in one place. Environment is selected with TEST_ENV / BASE_URL.
 */
export const test = base.extend<{ agentPage: AgentPage }>({
  agentPage: async ({ page }, use) => {
    const agentPage = new AgentPage(page);
    await agentPage.goto();
    await use(agentPage);
  },
});

export { expect };
