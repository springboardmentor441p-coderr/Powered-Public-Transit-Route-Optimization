import { defineConfig } from "@playwright/test";
import path from "path";

const repoRoot = path.resolve(__dirname, "..");

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: {
    timeout: 15_000,
  },
  retries: 0,
  workers: 1,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: "http://127.0.0.1:3000",
    viewport: { width: 1440, height: 900 },
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "python tests/e2e_backend_server.py",
      cwd: repoRoot,
      env: {
        ...process.env,
        PYTHONPATH: "src",
        ROUTERANKER_LAZY_GRAPH: "1",
      },
      url: "http://127.0.0.1:8000/api/v1/health",
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: "npm run start",
      cwd: __dirname,
      url: "http://127.0.0.1:3000/app/dashboard",
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});

