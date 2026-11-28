import { expect, test } from "@playwright/test";

test("user asks about the repository and sees a cited answer", async ({ page }) => {
  await page.route("**/api/repos/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/churn")) {
      await route.fulfill({ json: { data: [] } });
      return;
    }
    if (url.pathname === "/api/repos/ask") {
      await route.fulfill({
        json: {
          repo_id: 1410252778,
          thread_id: "test-thread",
          answer: "`findAvailableSeats` returns a boolean, not a seat count [1].",
          citations: [{
            file_path: "FlightBookingLLD.java",
            start_line: 186,
            end_line: 208,
            text: "public boolean findAvailableSeats(int flightId) { return true; }",
          }],
          results: [],
        },
      });
      return;
    }
    await route.fulfill({ json: { thread_id: "test-thread", messages: [] } });
  });

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Ask this repository" })).toBeVisible();
  await page.getByPlaceholder("Ask a question about your code…").fill(
    "Which function finds available seats, and does it return a count?",
  );
  await page.getByRole("button", { name: "Ask ↗" }).click();

  await expect(page.getByText("`findAvailableSeats` returns a boolean, not a seat count [1].")).toBeVisible();
  await expect(page.getByText("FlightBookingLLD.java · L186–L208")).toBeVisible();
});

test("shows the backend error when the repository ask fails", async ({ page }) => {
  await page.route("**/api/repos/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/churn")) {
      await route.fulfill({ json: { data: [] } });
      return;
    }
    await route.fulfill({ status: 503, json: { detail: "Repository retrieval is unavailable" } });
  });

  await page.goto("/");
  await page.getByPlaceholder("Ask a question about your code…").fill("find seats");
  await page.getByRole("button", { name: "Ask ↗" }).click();
  await expect(page.getByText("Repository retrieval is unavailable")).toBeVisible();
});
