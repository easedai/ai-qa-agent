import { test, expect } from '@playwright/test';

test.describe('AI QA Agent', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/');
  });

  test('home page loads with generator and agent actions', async ({ page }) => {
    await expect(page.getByRole('heading', { name: /AI QA Agent/i })).toBeVisible();
    await expect(page.getByTestId('generate-btn')).toBeVisible();
    await expect(page.getByTestId('agent-btn')).toBeVisible();
  });

  test('generates test cases from the sample requirement', async ({ page }) => {
    await page.getByRole('button', { name: 'Load sample' }).click();
    await page.getByTestId('generate-btn').click();
    await expect(page.locator('.card').first()).toBeVisible();
    await expect(page.locator('#summary')).toContainText('test cases');
  });

  test('runs the QA agent and shows its trace', async ({ page }) => {
    await page.getByRole('button', { name: 'Load sample' }).click();
    await page.getByTestId('agent-btn').click();
    await expect(page.locator('#agentPanel')).toBeVisible();
    await expect(page.locator('#agentPanel')).toContainText('QA agent trace');
    await expect(page.locator('#agentPanel')).toContainText('coverage review');
  });

  test('feature toggles are listed with integration states', async ({ page }) => {
    await expect(page.getByTestId('features-panel')).toBeVisible();
    await expect(page.getByTestId('feature-jira')).toBeVisible();
    await expect(page.getByTestId('feature-slack')).toBeVisible();
    await expect(page.getByTestId('feature-figma')).toBeVisible();
  });
});
