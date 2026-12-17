/**
 * Externalised, non-secret test data. Environment-specific values come
 * from environment variables; unique values keep tests data-independent
 * so they can run in parallel and in any order. See
 * docs/TESTING_STANDARDS.md.
 */
export const expectedFeatures = ['jira', 'slack', 'figma'] as const;

export const credentials = {
  email: process.env.TEST_USER_EMAIL ?? '',
  password: process.env.TEST_USER_PASSWORD ?? '',
};

export function uniqueEmail(workerIndex: number): string {
  const domain = process.env.TEST_EMAIL_DOMAIN ?? 'example.com';
  return `qa+${workerIndex}-${Date.now()}@${domain}`;
}
