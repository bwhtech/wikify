import type { Page } from "@playwright/test";
import { PREFIX } from "../helpers/env";
import { writePdfs } from "../helpers/pdf";
import { expect, test } from "../helpers/test";
import { uploadFile } from "../helpers/upload";
import { createProject, escapeRegExp } from "../helpers/wikify";

const NAME = `${PREFIX} documents ${Date.now()}`;
const TOTAL = 53;
const OLDEST = `${NAME} oldest_1`;
const LIST_API = /wikify\.api\.imports\.list_imports/;

const run = { project: "" };

const cards = (page: Page) => page.locator('a[href*="/wikify/import/"]');
const search = (page: Page) => page.getByRole("searchbox", { name: "Search documents by title" });

async function pickStatus(page: Page, status: string) {
	await page.getByRole("combobox", { name: "Status" }).click();
	await page.getByRole("option", { name: status, exact: true }).click();
}

// Inserted without start_import, so no job runs and nothing is paid for.
test.describe("document list", () => {
	test.beforeAll(async ({ api }, testInfo) => {
		test.setTimeout(180_000);
		run.project = await createProject(api, NAME);
		const [pdf] = writePdfs(testInfo.outputPath("pdfs"), [NAME]);
		const url = await uploadFile(api, pdf);
		for (let i = 1; i <= TOTAL; i++) {
			await api.call("frappe.client.insert", {
				doc: {
					doctype: "Wikify Import",
					import_title: i === 1 ? OLDEST : `${NAME} doc ${i}`,
					project: run.project,
					pdf: url,
					status: i === 1 ? "Failed" : "In Review",
				},
			});
		}
	});

	test(
		"F-DL-01 Load more reaches every document, and the count is the true total",
		{ tag: ["@functional", "@documents"] },
		async ({ page }) => {
			await page.goto(`/wikify/project/${run.project}`);
			await expect(cards(page)).toHaveCount(50);
			await expect(page.getByText(`${TOTAL} documents`, { exact: true })).toBeVisible();
			await expect(page.getByText(`50 of ${TOTAL} documents`)).toBeVisible();

			await page.getByRole("button", { name: "Load more" }).click();
			await expect(cards(page)).toHaveCount(TOTAL);
			await expect(page.getByRole("button", { name: "Load more" })).toHaveCount(0);
			await expect(cards(page).nth(50)).toBeFocused();
		},
	);

	test(
		"F-DL-02 search and status find a document that is not loaded, and live in the URL",
		{ tag: ["@functional", "@documents"] },
		async ({ page }) => {
			await page.goto(`/wikify/project/${run.project}`);
			await expect(cards(page)).toHaveCount(50);

			await search(page).fill("OLDEST_");
			await expect(cards(page)).toHaveCount(1);
			await expect(
				page.getByRole("link", { name: new RegExp(escapeRegExp(OLDEST)) }),
			).toBeVisible();
			await expect(page).toHaveURL(/q=OLDEST_/);

			await pickStatus(page, "Published");
			await expect(page.getByRole("heading", { name: "No documents match" })).toBeVisible();
			await expect(page.getByText("No documents yet")).toHaveCount(0);
			await page.reload();
			await expect(page.getByRole("heading", { name: "No documents match" })).toBeVisible();

			await page.getByRole("button", { name: "Clear all" }).click();
			await expect(cards(page)).toHaveCount(50);
			await expect(search(page)).toHaveValue("");

			await pickStatus(page, "Failed");
			await expect(cards(page)).toHaveCount(1);
			await expect(page.getByText(`1 of ${TOTAL} documents`)).toBeVisible();
		},
	);

	test(
		"F-DL-03 a failed load never looks like an empty project",
		{ tag: ["@functional", "@documents"] },
		async ({ page }) => {
			await page.route(LIST_API, (route) => route.abort());
			await page.goto(`/wikify/project/${run.project}`);
			await expect(page.getByRole("heading", { name: "Could not load documents" })).toBeVisible();
			await expect(page.getByText("No documents yet")).toHaveCount(0);

			await page.unroute(LIST_API);
			await page.getByRole("button", { name: "Try again" }).click();
			await expect(cards(page)).toHaveCount(50);
			// The old message fades out, and its button has the same name as the next one.
			await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);

			await page.route(LIST_API, (route) => route.fulfill({ status: 500, json: {} }));
			await page.getByRole("button", { name: "Load more" }).click();
			await expect(page.getByText("Could not load more documents.")).toBeVisible();
			await expect(cards(page)).toHaveCount(50);
			await page.unroute(LIST_API);
			await page.getByRole("button", { name: "Try again" }).click();
			await expect(cards(page)).toHaveCount(TOTAL);
		},
	);
});
