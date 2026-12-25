import { defineConfig, devices } from '@playwright/test'

const ci = process.env.CI !== undefined

export default defineConfig({
    testDir: './e2e',
    fullyParallel: true,
    forbidOnly: ci,
    retries: 0,
    // Each test starts its own server, whose start counts toward the test.
    timeout: 60_000,
    reporter: ci
        ? [['github'], ['html', { open: 'never' }]]
        : [['list'], ['html', { open: 'never' }]],
    use: {
        testIdAttribute: 'data-test',
        trace: 'retain-on-failure',
        screenshot: 'only-on-failure',
    },
    projects: [
        { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
        // Each engine enforces the content security policy and drags in its own way.
        {
            name: 'firefox',
            use: { ...devices['Desktop Firefox'] },
            testMatch: /(csp|genres)\.spec\.ts$/,
        },
    ],
})
