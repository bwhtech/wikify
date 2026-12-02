import type { Api } from "../helpers/api";
import { deleteImport } from "../helpers/cleanup";
import { PREFIX } from "../helpers/env";
import { expect, test } from "../helpers/test";
import { waitFor } from "../helpers/wait";
import { cloneImport, waitForImport, type WikiPage, wikiPages } from "../helpers/wikify";

const NAME = `${PREFIX} review ${Date.now()}`;
const BROKEN_TABLE = "| Organ | Role |\n| Kidney | Filters blood |\n| Ureter | Carries urine |";
const FIXED_TABLE = "| Organ | Role |\n|---|---|\n| Kidney | Filters blood |\n| Ureter | Carries urine |";
// Fix all re-reads pages with the vision model, one page at a time on the single worker.
const FIX_ALL_TIMEOUT = 3_600_000;

const run = { import: "", sourceDocument: "", wikiSpace: "" };

async function leafPages(api: Api): Promise<WikiPage[]> {
	return (await wikiPages(api, run.wikiSpace)).filter(
		(row) => !row.is_group && row.title !== "Contents" && row.title !== "Overview",
	);
}

// A page whose wiki text holds a table without its header line: a blocking lint spot.
async function breakTable(api: Api, page: WikiPage): Promise<string> {
	await api.setValue("Wiki Document", page.name, { content: `${page.content}\n\n${BROKEN_TABLE}` });
	const [section] = await api.getList("Source Section", {
		filters: { source_document: run.sourceDocument, wiki_document: page.name },
	});
	return `section_lint:${section.name}`;
}

async function review(api: Api) {
	return api.call("wikify.api.review.get_review", { import_name: run.import });
}

test.describe("review", () => {
	test.describe.configure({ mode: "serial" });

	test.beforeAll(async ({ api, fixture }) => {
		test.setTimeout(300_000);
		const clone = await cloneImport(api, fixture.source.import, {
			title: NAME,
			project: fixture.project,
		});
		run.import = clone.import;
		run.sourceDocument = clone.sourceDocument;
		run.wikiSpace = clone.wikiSpace;
	});

	test.afterAll(async ({ api }) => {
		if (run.import) await deleteImport(api, run.import);
	});

	test(
		"R-01 hover previews a blocking fix on the wiki, apply writes it, Logs has the line, Undo restores",
		{ tag: ["@functional", "@review", "@sanity"] },
		async ({ page, api }) => {
			const [target] = await leafPages(api);
			const spot = await breakTable(api, target);
			const broken = await api.getValue("Wiki Document", target.name, "content");

			await page.goto(`/wikify/import/${run.import}/wiki`);
			const tray = page.getByRole("region", { name: "Review spots" });
			const row = tray.getByRole("button", { name: /A table lost its header line/ }).first();
			const added = page.locator('.wikify-change[data-change="added"]');
			await row.hover();
			await expect(added.first()).toBeVisible();
			await expect(page.getByText("Preview", { exact: true })).toBeVisible();
			expect(await api.getValue("Wiki Document", target.name, "content")).toBe(broken);
			await page.getByRole("separator", { name: "Resize wiki and PDF" }).hover();
			await expect(added).toHaveCount(0);

			await row.click();
			const listed = (await review(api)).issues.find((issue: { id: string }) => issue.id === spot);
			await expect(page.getByRole("button", { name: new RegExp(`^${listed.first_page} of \\d+$`) })).toBeVisible();
			const selected = page.getByRole("group", { name: "Selected spot" });
			await expect(selected.getByText("A table lost its header line")).toBeVisible();
			await expect(page).toHaveURL(new RegExp(`spot=${spot.replace(":", "(:|%3A)")}`));
			await expect(added.first()).toBeVisible();
			await expect(page.getByText("Blocks publish").first()).toBeVisible();

			await selected.getByRole("button", { name: "Apply fix" }).click();
			await expect(page.getByText("Fixed on the wiki")).toBeVisible();
			await expect
				.poll(() => api.getValue("Wiki Document", target.name, "content"))
				.toContain(FIXED_TABLE);

			await page.goto(`/wikify/import/${run.import}/logs`);
			await expect(page.getByText(/Fixed: A table lost its header line/)).toBeVisible();

			await page.goto(`/wikify/import/${run.import}/wiki`);
			await page.getByRole("radio", { name: /^Done \d+/ }).click();
			await expect(page.getByText("A table lost its header line", { exact: true })).toBeVisible();
			await page.getByRole("button", { name: "Undo" }).first().click();
			await expect(page.getByText("Fix undone")).toBeVisible();
			await expect.poll(() => api.getValue("Wiki Document", target.name, "content")).toBe(broken);
			expect((await review(api)).issues.map((issue: { id: string }) => issue.id)).toContain(spot);
		},
	);

	test(
		"R-02 Fix all runs the suggested fix of every open spot",
		{ tag: ["@functional", "@review", "@llm"] },
		async ({ page, api }) => {
			test.setTimeout(FIX_ALL_TIMEOUT + 120_000);
			const spots = [];
			for (const target of (await leafPages(api)).slice(1, 3)) spots.push(await breakTable(api, target));
			const fixable = (await review(api)).summary.fixable;
			expect(fixable).toBeGreaterThanOrEqual(spots.length + 1);

			await page.goto(`/wikify/import/${run.import}/wiki`);
			await page.getByRole("button", { name: `Fix all (${fixable})` }).click();
			const dialog = page.getByRole("dialog");
			await expect(dialog.getByText(`Fix ${fixable} spots?`)).toBeVisible();
			await dialog.getByRole("button", { name: "Fix all", exact: true }).click();
			await expect(page.getByText(/Fixing \d+ of \d+/)).toBeVisible();

			await waitFor(
				() => review(api),
				(state) => !state.fixing,
				{ timeout: FIX_ALL_TIMEOUT, interval: 10_000, label: "Fix all finished" },
			);
			const after = await review(api);
			const open = after.issues.map((issue: { id: string }) => issue.id);
			for (const spot of spots) expect(open).not.toContain(spot);
			expect(after.reviewed.length).toBeGreaterThanOrEqual(spots.length);
		},
	);

	test(
		"R-03 clicking a flagged PDF page selects its spot and opens its wiki page",
		{ tag: ["@functional", "@review"] },
		async ({ page, api }) => {
			const issue = (await review(api)).issues.find(
				(found: { pages: number[]; target: { wiki_document?: string } }) =>
					found.pages.length && found.target.wiki_document,
			);
			await page.goto(`/wikify/import/${run.import}/wiki`);
			await page.getByRole("button", { name: `Review page ${issue.pages[0]}` }).click();
			await expect(page).toHaveURL(new RegExp(`page=${issue.target.wiki_document}`));
			const spot = new URL(page.url()).searchParams.get("spot");
			const chosen = (await review(api)).issues.find((found: { id: string }) => found.id === spot);
			expect(chosen.pages).toContain(issue.pages[0]);
			await expect(page.getByRole("group", { name: "Selected spot" })).toBeVisible();
		},
	);

	test(
		"R-04 publish with a blocking spot open asks to publish anyway, then the queue is read-only",
		{ tag: ["@functional", "@review", "@publish"] },
		async ({ page, api }) => {
			const [target] = await leafPages(api);
			await breakTable(api, { ...target, content: await api.getValue("Wiki Document", target.name, "content") });
			const blocks = (await review(api)).summary.blocks;
			expect(blocks).toBeGreaterThan(0);

			await page.goto(`/wikify/import/${run.import}/wiki`);
			await page.getByRole("button", { name: "Publish", exact: true }).click();
			const dialog = page.getByRole("dialog");
			await expect(dialog.getByText(/^Publish with \d+ spots? still blocking\?$/)).toBeVisible();
			await dialog.getByRole("button", { name: "Publish anyway" }).click();

			await waitForImport(api, run.import, "Published", 60_000);
			expect(await api.getValue("Wiki Space", run.wikiSpace, "is_published")).toBe(1);
			await expect(page.getByText("Edit pages in the Wiki app.")).toBeVisible();
			await expect(page.getByRole("region", { name: "Review spots" })).toHaveCount(0);
			await expect(page.getByRole("link", { name: "Open wiki" })).toBeVisible();
		},
	);

	test(
		"R-05 old overview, review, pdf and tree links land on the Wiki tab",
		{ tag: ["@functional", "@review"] },
		async ({ page, api }) => {
			const [issue] = (await review(api)).issues;
			await page.goto(`/wikify/import/${run.import}/review?item=${issue.id}`);
			await expect(page).toHaveURL(new RegExp(`/import/${run.import}/wiki\\?spot=`));
			expect(new URL(page.url()).searchParams.get("spot")).toBe(issue.id);

			await page.goto(`/wikify/import/${run.import}/overview`);
			await expect(page).toHaveURL(new RegExp(`/import/${run.import}/wiki$`));
			await page.goto(`/wikify/import/${run.import}/pdf`);
			await expect(page).toHaveURL(new RegExp(`/import/${run.import}/wiki$`));
			await page.goto(`/wikify/import/${run.import}/tree`);
			await expect(page).toHaveURL(new RegExp(`/import/${run.import}/wiki$`));
		},
	);

	test.describe("phone", () => {
		test.use({ viewport: { width: 390, height: 844 } });

		test(
			"R-06 at phone width the wiki fills the screen and nothing scrolls sideways",
			{ tag: ["@functional", "@review", "@mobile"] },
			async ({ page }) => {
				await page.goto(`/wikify/import/${run.import}/wiki`);
				await expect(page.getByRole("navigation", { name: "Wiki pages" })).toBeVisible();
				await expect(page.getByRole("button", { name: "Next page" })).toHaveCount(0);
				expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
			},
		);
	});
});
