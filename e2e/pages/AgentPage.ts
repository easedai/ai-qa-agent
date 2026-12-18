import { expect, type Locator, type Page } from '@playwright/test';

/**
 * Page Object for the AI QA Agent home page.
 * Locators and page actions live here and only here; specs describe
 * behaviour. Works against both frontends (Astryx and vanilla) because
 * they share the same data-testid hooks. See docs/TESTING_STANDARDS.md.
 */
export class AgentPage {
  readonly heading: Locator;
  readonly generateButton: Locator;
  readonly agentButton: Locator;
  readonly loadSampleButton: Locator;
  readonly summary: Locator;
  readonly agentPanel: Locator;
  readonly featuresPanel: Locator;
  readonly results: Locator;

  constructor(private readonly page: Page) {
    this.heading = page.getByRole('heading', { name: /Generate test cases|AI QA Agent/i }).first();
    this.generateButton = page.getByTestId('generate-btn');
    this.agentButton = page.getByTestId('agent-btn');
    this.loadSampleButton = page.getByRole('button', { name: 'Load sample' });
    this.summary = page.getByTestId('summary');
    this.agentPanel = page.getByTestId('agent-panel');
    this.featuresPanel = page.getByTestId('features-panel');
    this.results = page.getByTestId('results');
  }

  async goto(): Promise<void> {
    // Relative path: baseURL is environment-driven (playwright.config.ts).
    await this.page.goto('/');
  }

  async expectLoaded(): Promise<void> {
    await expect(this.heading).toBeVisible();
    await expect(this.generateButton).toBeVisible();
    await expect(this.agentButton).toBeVisible();
  }

  async loadSample(): Promise<void> {
    await this.loadSampleButton.click();
  }

  async generateFromSample(): Promise<void> {
    await this.loadSample();
    await this.generateButton.click();
    await expect(this.summary).toContainText('test cases');
  }

  async runAgentFromSample(): Promise<void> {
    await this.loadSample();
    await this.agentButton.click();
    await expect(this.agentPanel).toBeVisible();
    await expect(this.agentPanel).toContainText('QA agent trace');
  }

  async openSettings(): Promise<void> {
    await this.page.getByRole('button', { name: /settings/i }).first().click();
    await expect(this.featuresPanel).toBeVisible();
  }

  featureToggle(name: string): Locator {
    return this.page.getByTestId(`feature-${name}`);
  }
}
