import { test, expect } from './fixtures';
import { expectedFeatures } from './data/test-data';

/**
 * Tags: slice the suite with --grep, e.g.
 *   npx playwright test --grep @smoke
 *   npx playwright test --grep @regression --grep-invert @agent
 * Standards: docs/TESTING_STANDARDS.md (POM, data independence,
 * no hard-coding, environment-driven config).
 */
test.describe('AI QA Agent', () => {
  test('home page loads with generator and agent actions @smoke @ui', async ({ agentPage }) => {
    await agentPage.expectLoaded();
  });

  test('generates test cases from the sample requirement @smoke @regression @functional', async ({ agentPage }) => {
    await agentPage.generateFromSample();
    await expect(agentPage.results).toContainText('TC-001');
  });

  test('runs the QA agent and shows its trace @regression @agent', async ({ agentPage }) => {
    await agentPage.runAgentFromSample();
    await expect(agentPage.agentPanel).toContainText('coverage review');
    await expect(agentPage.agentPanel).toContainText('test code review');
  });

  test('feature toggles are listed with integration states @regression @ui', async ({ agentPage }) => {
    await expect(agentPage.featuresPanel).toBeVisible();
    for (const feature of expectedFeatures) {
      await expect(agentPage.featureToggle(feature)).toBeVisible();
    }
  });
});
