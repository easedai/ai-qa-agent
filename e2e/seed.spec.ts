import { test, expect } from './fixtures';

/**
 * Seed test for the Playwright Test Agents (planner/generator/healer).
 * Gets the app into a ready state so the planner can explore from here.
 * Regenerate agent definitions after Playwright upgrades:
 *   npx playwright init-agents --loop=vscode
 */
test.describe('Seed @smoke', () => {
  test('seed: app is ready', async ({ agentPage }) => {
    await agentPage.goto();
    await expect(agentPage.generateButton).toBeVisible();
  });
});
