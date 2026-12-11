import { test, expect, type Page } from "@playwright/test";

interface PageDiagnostics {
  consoleErrors: string[];
  pageErrors: string[];
  apiFailures: string[];
  externalTileFailures: string[];
}

function attachDiagnostics(page: Page): PageDiagnostics {
  const diag: PageDiagnostics = {
    consoleErrors: [],
    pageErrors: [],
    apiFailures: [],
    externalTileFailures: [],
  };

  page.on("console", (msg) => {
    if (msg.type() === "error") {
      const txt = msg.text();
      if (txt.includes("cartocdn.com") || txt.includes("basemaps")) {
        diag.externalTileFailures.push(txt);
      } else {
        diag.consoleErrors.push(txt);
      }
    }
  });

  page.on("pageerror", (err) => {
    diag.pageErrors.push(err.message);
  });

  page.on("response", (res) => {
    const url = res.url();
    if (res.status() >= 500) {
      if (url.includes("127.0.0.1:8000") || url.includes("127.0.0.1:3000")) {
        diag.apiFailures.push(`${res.status()} ${url}`);
      } else {
        diag.externalTileFailures.push(`${res.status()} ${url}`);
      }
    }
  });

  return diag;
}

const ALL_PAGES = [
  { path: "/app/dashboard", text: /Bengaluru|Routes|Patterns|Quality/i },
  { path: "/app/explorer", text: /Routes|Stops|Map/i },
  { path: "/app/routes", text: /1030|Pattern|Stop/i },
  { path: "/app/optimization", text: /Predictive Multi-Obj|Generate Alternatives|Optimization/i },
  { path: "/app/scenarios", text: /Create Scenario|Network-Level Scenarios/i },
  { path: "/app/reports", text: /Quality|Restriction|CSV/i },
  { path: "/app/traffic", text: /Feed Not Connected|Unavailable|Traffic/i },
  { path: "/app/demand", text: /Historical data unavailable|Unavailable|Demand/i },
  { path: "/app/vehicles", text: /Feed Not Connected|Unavailable|Vehicle/i },
];

test.describe("RouteRanker E2E Browser Validation", () => {
  test("All 9 pages render cleanly at desktop, tablet, and mobile viewports without JS/API errors or overflow", async ({ page }) => {
    for (const vp of [
      { width: 1440, height: 900 },
      { width: 1024, height: 768 },
      { width: 375, height: 812 },
    ]) {
      await page.setViewportSize(vp);
      const diag = attachDiagnostics(page);

      for (const pg of ALL_PAGES) {
        await page.goto(pg.path, { waitUntil: "domcontentloaded" });
        await page.waitForTimeout(800);
        await expect(page.locator("body")).toContainText(pg.text);
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth > window.innerWidth + 2
        );
        expect(overflow, `Horizontal overflow on ${pg.path} at ${vp.width}x${vp.height}`).toBe(false);
      }

      expect(diag.pageErrors, `Unhandled page errors at ${vp.width}x${vp.height}`).toEqual([]);
      expect(diag.apiFailures, `Backend 5xx failures at ${vp.width}x${vp.height}`).toEqual([]);
      expect(diag.consoleErrors, `Console errors at ${vp.width}x${vp.height}`).toEqual([]);
    }
  });

  test("Workflow A: Network Explorer initializes MapLibre, loads routes/stops, selects route, and resizes", async ({ page }) => {
    const diag = attachDiagnostics(page);
    await page.goto("/app/explorer", { waitUntil: "networkidle" });

    // MapLibre canvas must initialize
    const canvas = page.locator(".maplibregl-canvas");
    await expect(canvas).toBeVisible();
    const boxDesktop = await canvas.boundingBox();
    expect(boxDesktop).not.toBeNull();
    expect((boxDesktop?.width ?? 0) > 200 && (boxDesktop?.height ?? 0) > 200).toBe(true);

    // Select first route card in the explorer list
    const firstRouteCard = page.locator("div.cursor-pointer").filter({ hasText: /trips/i }).first();
    await expect(firstRouteCard).toBeVisible();
    await firstRouteCard.click();
    await expect(page.locator("body")).toContainText(/Selected Route:/i);
    await page.waitForTimeout(500);

    // Resize to tablet and confirm MapLibre canvas resizes cleanly
    await page.setViewportSize({ width: 1024, height: 768 });
    await page.waitForTimeout(400);
    const boxTablet = await canvas.boundingBox();
    expect(boxTablet).not.toBeNull();
    expect((boxTablet?.width ?? 0) > 200).toBe(true);

    expect(diag.pageErrors).toEqual([]);
    expect(diag.apiFailures).toEqual([]);
  });

  test("Workflow B: Route Analysis inspects route 1030, pattern details, and GeoJSON map", async ({ page }) => {
    const diag = attachDiagnostics(page);
    await page.goto("/app/routes?routeId=1030", { waitUntil: "networkidle" });

    await expect(page.locator("body")).toContainText(/1030/);
    await expect(page.locator("body")).toContainText(/Dir 0|Complete Topology/);
    await expect(page.locator(".maplibregl-canvas")).toBeVisible();

    expect(diag.pageErrors).toEqual([]);
    expect(diag.apiFailures).toEqual([]);
  });

  test("Workflow C: Optimization predictive mode executes real FastAPI endpoint and renders real response", async ({ page }) => {
    const diag = attachDiagnostics(page);
    await page.goto("/app/optimization", { waitUntil: "networkidle" });

    await page.getByRole("button", { name: /Predictive Multi-Obj/i }).click();
    const postPromise = page.waitForResponse(
      (res) => res.url().includes("/api/v1/optimization/predictive") && res.request().method() === "POST"
    );
    await page.getByRole("button", { name: /Generate Alternatives/i }).click();

    const apiResp = await postPromise;
    expect([200, 202]).toContain(apiResp.status());

    await expect(page.locator("body")).toContainText("Schedule & Topology Baseline", { timeout: 15_000 });
    await expect(page.locator("body")).toContainText("Unavailable");
    await expect(page.locator("body")).toContainText("Optimal Trade-off");
    await expect(page.locator("body")).toContainText("Effective Weights");
    await expect(page.locator("body")).toContainText("Excluded Objectives");
    expect(diag.pageErrors).toEqual([]);
    expect(diag.apiFailures).toEqual([]);
  });

  test("Error Handling: Optimization invalid stop and Scenario invalid operation display safe errors", async ({ page }) => {
    const diag = attachDiagnostics(page);

    // 1. Real 404 from FastAPI for unknown origin stop
    await page.goto("/app/optimization", { waitUntil: "networkidle" });
    await page.getByRole("button", { name: /Predictive Multi-Obj/i }).click();
    const originInput = page.locator("form input").first();
    await originInput.fill("UNKNOWN_STOP_999");
    await page.getByRole("button", { name: /Generate Alternatives/i }).click();
    await expect(page.locator("body")).toContainText(/not found|404/i);
    await expect(page.locator("body")).not.toContainText(/Traceback|site-packages|D:\\/i);

    // 2. Real 422 from FastAPI for invalid REMOVE_ROUTE target on scenarios
    await page.goto("/app/scenarios", { waitUntil: "networkidle" });
    await page.getByRole("button", { name: /Network-Level Scenarios/i }).click();
    const form = page.locator("form").filter({ hasText: "Create Network Scenario" });
    await form.locator("select").selectOption("REMOVE_ROUTE");
    await form.locator('input[placeholder="e.g. R-101"]').fill("INVALID_ROUTE_XYZ");
    await page.getByRole("button", { name: /Create Network Scenario/i }).click();
    await expect(page.locator("body")).toContainText(/failed validation|unknown route_id|422/i);
    await expect(page.locator("body")).not.toContainText(/Traceback|site-packages|D:\\/i);

    expect(diag.pageErrors).toEqual([]);
  });

  test("Workflow D: Network Scenarios creates, evaluates, and persists across page reload", async ({ page }) => {
    const diag = attachDiagnostics(page);
    await page.goto("/app/scenarios", { waitUntil: "networkidle" });

    await page.getByRole("button", { name: /Network-Level Scenarios/i }).click();
    const uniqueName = `E2E_Network_Scn_${Date.now()}`;
    const nameInput = page.locator("form").filter({ hasText: "Create Network Scenario" }).locator("input").first();
    await nameInput.fill(uniqueName);
    await page.getByRole("button", { name: /Create Network Scenario/i }).click();

    await expect(page.locator("body")).toContainText(uniqueName);
    await page.getByRole("button", { name: /Evaluate vs Baseline/i }).click();

    await expect(page.locator("body")).toContainText("Evaluated");
    await expect(page.locator("body")).toContainText("Scheduled Vehicle-km");

    // Reload page and confirm persisted scenario remains listed
    await page.reload({ waitUntil: "networkidle" });
    await page.getByRole("button", { name: /Network-Level Scenarios/i }).click();
    await expect(page.locator("body")).toContainText(uniqueName);

    expect(diag.pageErrors).toEqual([]);
    expect(diag.apiFailures).toEqual([]);
  });

  test("Workflow E: Predictive modules show explicit disabled/unavailable states without fake live data", async ({ page }) => {
    const diag = attachDiagnostics(page);

    await page.goto("/app/traffic", { waitUntil: "networkidle" });
    await expect(page.locator("body")).toContainText(/Feed Not Connected|Unavailable/i);

    await page.goto("/app/demand", { waitUntil: "networkidle" });
    await expect(page.locator("body")).toContainText(/Historical data unavailable|Unavailable/i);

    await page.goto("/app/vehicles", { waitUntil: "networkidle" });
    await expect(page.locator("body")).toContainText(/Feed Not Connected|Unavailable/i);

    expect(diag.pageErrors).toEqual([]);
    expect(diag.apiFailures).toEqual([]);
  });
});

