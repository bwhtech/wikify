import type { Page } from "@playwright/test";
import { PREFIX } from "../helpers/env";
import { expect, test } from "../helpers/test";
import { cloneImport, createProject, escapeRegExp, type WikiPage, wikiPages } from "../helpers/wikify";

const NAME = `${PREFIX} home ${Date.now()}`;
const PUBLISHED = `${NAME} published`;
const DRAFT = `${NAME} draft`;
const CAMPUS = `${NAME} campus`;

const run = { project: "", import: "", campus: "", pages: [] as (WikiPage & { route: string })[] };

async function pickProject(page: Page) {
	await page.getByRole("button", { name: "Filter by Project", exact: true }).click();
	await page.getByRole("option", { name: new RegExp(`^${escapeRegExp(NAME)}`) }).click();
	await page.keyboard.press("Escape");
}

// List rows and grid cards are links to the published pages of this run's import.
function rows(page: Page) {
	return page.locator(run.pages.map((row) => `a[href="/${row.route}"]`).join(", "));
}

test.describe("1.0 Home", () => {
	test.beforeAll(async ({ api, fixture }) => {
		test.setTimeout(600_000);
		run.project = await createProject(api, NAME);
		const published = await cloneImport(api, fixture.source.import, {
			title: PUBLISHED,
			project: run.project,
		});
		await cloneImport(api, fixture.source.import, { title: DRAFT, project: run.project });
		const { issues } = await api.call("wikify.api.review.get_review", { import_name: published.import });
		await api.call("wikify.api.imports.publish", {
			import_name: published.import,
			accepted_blocks: issues.filter((issue) => issue.severity === "blocks").map((issue) => issue.id),
		});
		run.import = published.import;
		run.campus = (
			await api.call("frappe.client.insert", {
				doc: { doctype: "Wikify Category", filter: "Campus", label: CAMPUS },
			})
		).name;
		const leaves = (await wikiPages(api, published.wikiSpace)).filter((row) => !row.is_group);
		run.pages = await Promise.all(
			leaves.map(async (row) => ({
				...row,
				route: await api.getValue("Wiki Document", row.name, "route"),
			})),
		);
	});

	test(
		"H-01 / opens Home project-wise, a project filter drills down to its published pages and lives in the URL @functional @home",
		{ tag: ["@functional", "@home", "@sanity"] },
		async ({ page }) => {
			await page.goto("/wikify/");
			await expect(page).toHaveURL(/\/wikify\/home$/);
			await expect(page.getByRole("heading", { level: 2, name: "Projects" })).toBeVisible();
			await pickProject(page);
			await expect(page).toHaveURL(new RegExp(`project=${run.project}`));

			const pagesCard = page.getByRole("button", { name: /Pages/ });
			await expect(pagesCard).toContainText(new RegExp(`^${run.pages.length}\\s*(/|Pages)`));
			await expect(rows(page)).toHaveCount(Math.min(run.pages.length, 50));
			await expect(page.getByText(DRAFT)).toHaveCount(0);

			await page.reload();
			await expect(rows(page)).toHaveCount(Math.min(run.pages.length, 50));
			await page.goBack();
			await expect(page).not.toHaveURL(/project=/);
		},
	);

	test("H-02 a row opens the published wiki page @functional @home", { tag: ["@functional", "@home"] }, async ({
		page,
	}) => {
		await page.goto(`/wikify/home?project=${run.project}`);
		const link = rows(page).first();
		const href = await link.getAttribute("href");
		const target = run.pages.find((row) => `/${row.route}` === href);
		expect(target).toBeTruthy();
		await link.click();
		await expect(page).toHaveURL(new RegExp(`${escapeRegExp(href!)}$`));
		await expect(page.getByRole("main").getByRole("heading", { level: 1, name: target!.title })).toBeVisible();
	});

	test(
		"H-03 search narrows the list and is saved in the URL @functional @home",
		{ tag: ["@functional", "@home"] },
		async ({ page }) => {
			const target = run.pages.find(
				(row) => run.pages.filter((other) => other.title === row.title).length === 1,
			)!;
			await page.goto(`/wikify/home?project=${run.project}`);
			await page.getByRole("searchbox", { name: "Search wiki pages" }).fill(target.title);
			await expect(page).toHaveURL(/[?&]q=/);
			await expect(rows(page).filter({ hasText: target.title }).first()).toBeVisible();
			await expect.poll(() => rows(page).count()).toBeLessThan(run.pages.length);
		},
	);

	test(
		"H-04 the Grid view shows cards and is remembered after a reload @functional @home",
		{ tag: ["@functional", "@home"] },
		async ({ page }) => {
			await page.goto(`/wikify/home?project=${run.project}`);
			await page.getByRole("radio", { name: "Grid" }).click();
			const card = rows(page).first();
			await expect(card).toContainText(/·\s*.+ ago/);

			await page.reload();
			await expect(page.getByRole("radio", { name: "Grid" })).toBeChecked();
			await expect(rows(page).first()).toContainText(/·\s*.+ ago/);

			await page.getByRole("radio", { name: "List" }).click();
			expect(await page.evaluate(() => localStorage.getItem("wikify.home.view"))).toBe("list");
		},
	);

	test(
		"H-05 a Campus set on a document filters Home to its pages @functional @home",
		{ tag: ["@functional", "@home"] },
		async ({ page, api }) => {
			await api.call("wikify.api.categories.set_values", {
				doctype: "Wikify Import",
				name: run.import,
				filter: "Campus",
				values: [run.campus],
			});

			await page.goto(`/wikify/home?campus=${run.campus}&by=pages`);
			await expect(rows(page)).toHaveCount(Math.min(run.pages.length, 50));
		},
	);
});
