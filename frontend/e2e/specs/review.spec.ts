import type { Api } from "../helpers/api";
import { deleteImport } from "../helpers/cleanup";
import { PREFIX } from "../helpers/env";
import { expect, test } from "../helpers/test";
import { cloneImport, waitForImport, type WikiPage, wikiPages } from "../helpers/wikify";

const NAME = `${PREFIX} review ${Date.now()}`;
const BROKEN_TABLE = "| Organ | Role |\n| Kidney | Filters blood |\n| Ureter | Carries urine |";
const FIXED_TABLE = "| Organ | Role |\n|---|---|\n| Kidney | Filters blood |\n| Ureter | Carries urine |";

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
		"R-01 hover previews a blocking fix on the wiki, apply writes it, Activity has the step, Undo restores",
		{ tag: ["@functional", "@review", "@sanity"] },
		async ({ page, api }) => {
			const [target] = await leafPages(api);
			const spot = await breakTable(api, target);
			const broken = await api.getValue("Wiki Document", target.name, "content");

			await page.goto(`/wikify/import/${run.import}/wiki`);
			const tray = page.getByRole("region", { name: "Review spots" });
			const row = tray.getByRole("button", { name: /A table lost its header line/ }).first();
			const added = page.locator('.wikify-change[data-change="added"]');
			// The first move of a page has no distance, and the list ignores a pointer that stands still.
			await page.mouse.move(1, 1);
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
			await expect(page.getByRole("group", { name: "Selected spot" }).getByText("Blocks publishing", { exact: true })).toBeVisible();

			await selected.getByRole("button", { name: "Apply fix" }).click();
			await expect(page.getByText("Fixed on the wiki")).toBeVisible();
			await expect
				.poll(() => api.getValue("Wiki Document", target.name, "content"))
				.toContain(FIXED_TABLE);

			await page.goto(`/wikify/import/${run.import}/activity`);
			const reviewed = page.getByRole("region", { name: "Reviewed spots" }).last();
			await expect(reviewed.getByText("A table lost its header line", { exact: true })).toBeVisible();

			await page.goto(`/wikify/import/${run.import}/wiki`);
			await page.getByRole("button", { name: /^Done \d+/ }).click();
			await expect(page.getByText("A table lost its header line", { exact: true })).toBeVisible();
			await page.getByRole("button", { name: "Undo" }).first().click();
			await expect(page.getByText("Fix undone")).toBeVisible();
			await expect.poll(() => api.getValue("Wiki Document", target.name, "content")).toBe(broken);
			expect((await review(api)).issues.map((issue: { id: string }) => issue.id)).toContain(spot);
		},
	);

	test(
		"R-03 clicking a flagged PDF page selects its spot and opens its wiki page",
		{ tag: ["@functional", "@review"] },
		async ({ page, api }) => {
			const [target] = await leafPages(api);
			const spot = await breakTable(api, target);
			const issue = (await review(api)).issues.find((found: { id: string }) => found.id === spot);
			await page.goto(`/wikify/import/${run.import}/wiki`);
			await page.getByRole("button", { name: `Review page ${issue.pages[0]}`, exact: true }).click();
			await expect(page).toHaveURL(new RegExp(`page=${issue.target.wiki_document}`));
			const chosenId = new URL(page.url()).searchParams.get("spot");
			const chosen = (await review(api)).issues.find((found: { id: string }) => found.id === chosenId);
			expect(chosen.pages).toContain(issue.pages[0]);
			await expect(page.getByRole("group", { name: "Selected spot" })).toBeVisible();
		},
	);

	test(
		"R-07 a spot opens in place of the list, takes a question, and steps through the queue",
		{ tag: ["@functional", "@review"] },
		async ({ page, api }) => {
			for (const target of (await leafPages(api)).slice(1, 3)) await breakTable(api, target);
			const { issues } = await review(api);
			expect(issues.length).toBeGreaterThan(1);

			await page.goto(`/wikify/import/${run.import}/wiki`);
			const tray = page.getByRole("region", { name: "Review spots" });
			await expect(tray.locator("[data-spot]").first()).toBeVisible();
			// The test site has no model key, so it does not offer the assistant.
			await page.evaluate(() => {
				(window as any).permissions.can_use_assistant = true;
			});
			await tray.locator("[data-spot]").first().click();
			await expect(tray.getByText(`1 of ${issues.length}`, { exact: true })).toBeVisible();
			await expect(tray.locator("[data-spot]")).toHaveCount(0);
			await expect(tray.getByRole("button", { name: "Previous spot" })).toBeDisabled();

			await tray.getByRole("button", { name: "Ask assistant" }).click();
			await expect(tray.getByRole("textbox", { name: "Ask assistant" })).toBeFocused();
			await page.keyboard.press("Escape");
			await expect(tray.getByRole("button", { name: "Ask assistant" })).toBeFocused();

			await tray.getByRole("button", { name: "Next spot" }).click();
			await expect(tray.getByText(`2 of ${issues.length}`, { exact: true })).toBeVisible();
			const spot = new URL(page.url()).searchParams.get("spot");
			await expect(tray.getByRole("heading", { level: 3 })).toHaveText(
				issues.find((issue: { id: string }) => issue.id === spot).title,
			);

			await tray.getByRole("button", { name: "All spots" }).click();
			await expect(page).not.toHaveURL(/spot=/);
			await expect(tray.locator("[data-spot]")).toHaveCount(issues.length);
		},
	);

	test(
		"R-08 the tray drags by its grip, stays inside the wiki pane, remembers its place and docks on double-click",
		{ tag: ["@functional", "@review"] },
		async ({ page }) => {
			await page.goto(`/wikify/import/${run.import}/wiki`);
			const tray = page.getByRole("region", { name: "Review spots" });
			const heading = tray.getByRole("heading", { level: 2 });
			const grip = tray.getByRole("button", { name: /^Move the tray/ });
			const pane = tray.locator("xpath=ancestor::div[contains(@class, 'relative')][1]");
			const docked = await tray.boundingBox();

			async function dragBy(dx: number, dy: number) {
				const box = await grip.boundingBox();
				const x = box.x + box.width / 2;
				const y = box.y + box.height / 2;
				await page.mouse.move(x, y);
				await page.mouse.down();
				await page.mouse.move(x + dx, y + dy, { steps: 5 });
				await page.mouse.up();
			}

			await dragBy(-40, -200);
			const moved = await tray.boundingBox();
			expect(moved.x).toBeCloseTo(docked.x - 40, 0);
			expect(moved.y).toBeCloseTo(docked.y - 200, 0);

			await dragBy(-3000, -3000);
			const bounds = await pane.boundingBox();
			const clamped = await tray.boundingBox();
			expect(clamped.x).toBeCloseTo(bounds.x + 8, 0);
			expect(clamped.y).toBeCloseTo(bounds.y + 8, 0);

			await page.reload();
			await expect(heading).toBeVisible();
			expect((await tray.boundingBox()).y).toBeCloseTo(clamped.y, 0);

			await grip.dblclick();
			await expect.poll(async () => (await tray.boundingBox()).x).toBeCloseTo(docked.x, 0);
			await expect.poll(async () => (await tray.boundingBox()).y).toBeCloseTo(docked.y, 0);

			await grip.focus();
			await page.keyboard.press("ArrowUp");
			await page.keyboard.press("Shift+ArrowUp");
			expect((await tray.boundingBox()).y).toBeCloseTo(docked.y - 144, 0);
			await page.reload();
			await expect(heading).toBeVisible();
			expect((await tray.boundingBox()).y).toBeCloseTo(docked.y - 144, 0);
			await grip.press("Home");
			expect((await tray.boundingBox()).y).toBeCloseTo(docked.y, 0);
		},
	);

	test(
		"R-17 a filter narrows the list and the paging, and the keyboard keeps its place without swapping the pages",
		{ tag: ["@functional", "@review"] },
		async ({ page, api }) => {
			for (const target of (await leafPages(api)).slice(1, 3)) await breakTable(api, target);
			const { issues } = await review(api);
			// Answered here, because the fixture may hold no spot of another type.
			await page.route(/wikify\.api\.review\.get_review/, async (route) => {
				const response = await route.fetch();
				const { data } = await response.json();
				data.issues = data.issues.map((issue: { severity: string; category: string }, index: number) =>
					index ? { ...issue, severity: "blocks" } : { ...issue, severity: "review", category: "text" },
				);
				await route.fulfill({ response, json: { data } });
			});

			await page.goto(`/wikify/import/${run.import}/wiki`);
			const tray = page.getByRole("region", { name: "Review spots" });
			const rows = tray.locator("[data-spot]");
			const blockers = tray.getByRole("button", { name: /^Blockers/ });
			await expect(rows).toHaveCount(issues.length);
			await blockers.click();
			await expect(blockers).toHaveAttribute("aria-pressed", "true");
			await expect(rows).toHaveCount(issues.length - 1);

			const url = page.url();
			const peeked = page.waitForRequest(/preview_fix/, { timeout: 1000 }).catch(() => null);
			await rows.first().focus();
			await page.keyboard.press("ArrowDown");
			await expect(rows.nth(1)).toBeFocused();
			expect(await peeked).toBeNull();
			expect(page.url()).toBe(url);

			await page.keyboard.press("Enter");
			await expect(tray.getByText(`2 of ${issues.length - 1}`, { exact: true })).toBeVisible();
			await expect(tray.getByRole("group", { name: "Selected spot" })).toBeFocused();
			await expect(tray.getByRole("status").first()).toContainText(`Spot 2 of ${issues.length - 1}. Blocks publishing.`);
			await page.keyboard.press("Escape");
			await expect(rows.nth(1)).toBeFocused();
		},
	);

	test(
		"R-18 Auto-fix names its spots and says what it costs, and a spot that fails to load can be loaded again",
		{ tag: ["@functional", "@review"] },
		async ({ page, api }) => {
			const [target] = await leafPages(api);
			await breakTable(api, target);
			const plan = await api.call("wikify.api.review.get_auto_fix_plan", { import_name: run.import });
			await page.goto(`/wikify/import/${run.import}/wiki`);
			const tray = page.getByRole("region", { name: "Review spots" });
			await tray.getByRole("button", { name: /^Auto-fix/ }).click();
			const dialog = page.getByRole("dialog");
			await expect(dialog.getByRole("listitem")).toHaveCount(plan.spots.length);
			await expect(dialog).toContainText("Add the missing table header lines");
			await expect(dialog).toContainText("free");
			await dialog.getByRole("button", { name: "Cancel" }).click();
			await expect(dialog).toHaveCount(0);

			const detail = /wikify\.api\.review\.get_issue/;
			await page.route(detail, (route) => route.fulfill({ status: 500, json: { errors: [] } }));
			await tray.locator("[data-spot]").first().click();
			await expect(tray.getByRole("alert")).toHaveText("Could not load this spot.");
			await page.unroute(detail);
			await tray.getByRole("button", { name: "Try again" }).click();
			await expect(tray.getByRole("heading", { level: 3 })).toBeVisible();
		},
	);

	test(
		"R-09 the contents tree hides into a rail by button or Ctrl+\\, stays hidden after a reload, and Show PDF sits in the article",
		{ tag: ["@functional", "@review"] },
		async ({ page, api }) => {
			const leaves = await leafPages(api);
			await page.goto(`/wikify/import/${run.import}/wiki`);
			const tree = page.getByRole("navigation", { name: "Wiki pages" });
			await expect(tree.getByText(NAME, { exact: true })).toBeVisible();
			await expect(tree.getByRole("button", { name: NAME, exact: true })).toHaveCount(0);
			await expect(tree.getByText(leaves[0].title, { exact: true })).toBeVisible();
			await expect(page.locator(".wiki-page-body h1, .wiki-page-body h2").filter({ hasText: /^Contents$/ })).toHaveCount(0);

			await tree.getByRole("button", { name: "Hide tree" }).click();
			await expect(tree).toHaveCount(0);
			await page.reload();
			await expect(page.getByRole("button", { name: "Show tree" })).toBeVisible();
			await expect(tree).toHaveCount(0);

			await page.keyboard.press("Control+Backslash");
			await expect(tree).toBeVisible();

			await page.getByRole("button", { name: "Hide PDF" }).click();
			await page.getByRole("button", { name: "Show PDF" }).click();
			await expect(page.getByRole("separator", { name: "Resize wiki and PDF" })).toBeVisible();
			await expect(page.getByRole("button", { name: "Show PDF" })).toHaveCount(0);
		},
	);

	test(
		"R-10 hovering a spot shows its page in the tree, wiki and PDF, and a tree click turns the PDF while a spot is open",
		{ tag: ["@functional", "@review"] },
		async ({ page, api }) => {
			const leaves = await leafPages(api);
			const [other, target] = [leaves[0], leaves.at(-1)];
			const spot = await breakTable(api, target);
			const issue = (await review(api)).issues.find((found: { id: string }) => found.id === spot);
			const rendered = await api.call("wikify.api.wiki.render_wiki_page", { wiki_document: other.name });
			const otherStart = rendered.page_start;
			expect(otherStart).not.toBe(issue.first_page);

			const tree = page.getByRole("navigation", { name: "Wiki pages" });
			const current = tree.locator('[aria-current="page"]');
			const heading = page.locator("article h1");
			const pdfAt = (pageNo: number) => page.getByRole("button", { name: new RegExp(`^${pageNo} of \\d+$`) });
			const row = page
				.getByRole("region", { name: "Review spots" })
				.locator("[data-spot]", { hasText: issue.title })
				.filter({ hasText: `p. ${issue.target.page_no}` })
				.first();

			await page.goto(`/wikify/import/${run.import}/wiki?page=${other.name}`);
			await expect(pdfAt(otherStart)).toBeVisible();

			// The first move of a page has no distance, and the list ignores a pointer that stands still.
			await page.mouse.move(1, 1);
			await row.hover();
			await expect(current).toContainText(target.title);
			await expect(heading).toHaveText(target.title);
			await expect(pdfAt(issue.first_page)).toBeVisible();
			await page.getByRole("separator", { name: "Resize wiki and PDF" }).hover();
			await expect(current).toContainText(other.title);
			await expect(heading).toHaveText(other.title);
			await expect(pdfAt(otherStart)).toBeVisible();

			await row.click();
			await expect(current).toContainText(target.title);
			await expect(pdfAt(issue.first_page)).toBeVisible();
			await tree.getByText(other.title, { exact: true }).click();
			await expect(heading).toHaveText(other.title);
			await expect(pdfAt(otherStart)).toBeVisible();
			await tree.getByText(target.title, { exact: true }).click();
			await expect(pdfAt(issue.first_page)).toBeVisible();
		},
	);

	test(
		"R-13 the tree is one tab stop with arrow keys, a filter keeps the parents, and a spot opens its page in a closed group with its count",
		{ tag: ["@functional", "@review"] },
		async ({ page, api }) => {
			const all = await wikiPages(api, run.wikiSpace);
			const target = (await leafPages(api)).findLast((leaf) =>
				all.some((group) => group.name === leaf.parent_wiki_document),
			);
			const group = all.find((row) => row.name === target.parent_wiki_document);
			const spot = await breakTable(api, target);

			await page.goto(`/wikify/import/${run.import}/wiki`);
			const tree = page.getByRole("tree", { name: "Wiki pages" });
			const rows = tree.getByRole("treeitem");
			const row = (name: string) => tree.locator(`[data-page="${name}"]`);
			await expect(row(target.name)).toHaveAttribute("aria-label", /\d+ open spots?/);
			await expect(tree.locator('[role="treeitem"][tabindex="0"]')).toHaveCount(1);
			const shown = await rows.count();

			await row(group.name).focus();
			await page.keyboard.press("ArrowLeft");
			await expect(row(group.name)).toHaveAttribute("aria-expanded", "false");
			await expect(row(group.name)).toHaveAttribute("aria-label", /\d+ open spots?/);
			await expect(row(target.name)).toHaveCount(0);
			await page.keyboard.press("Home");
			await expect(rows.first()).toBeFocused();
			await page.keyboard.press("End");
			await expect(rows.last()).toBeFocused();

			await page.goto(`/wikify/import/${run.import}/wiki`);
			await page.getByRole("button", { name: "Collapse all" }).click();
			await expect(row(target.name)).toHaveCount(0);
			const issue = (await review(api)).issues.find((found: { id: string }) => found.id === spot);
			await page
				.getByRole("region", { name: "Review spots" })
				.locator("[data-spot]", { hasText: issue.title })
				.filter({ hasText: `p. ${issue.target.page_no}` })
				.first()
				.click();
			await expect(row(target.name)).toHaveAttribute("aria-current", "page");

			const filter = page.getByLabel("Filter pages by title");
			await filter.fill(target.title);
			await expect(row(target.name)).toBeVisible();
			await expect(row(group.name)).toBeVisible();
			await filter.fill("no such page title");
			await expect(rows).toHaveCount(0);
			await filter.press("Escape");
			await expect(filter).toHaveValue("");
			await expect(row(target.name)).toBeVisible();
			expect(await rows.count()).toBeLessThanOrEqual(shown);

			await row(group.name).focus();
			await page.keyboard.press("Enter");
			await expect(page).toHaveURL(new RegExp(`page=${group.name}`));
		},
	);

	test(
		"R-14 a long PDF with mixed page sizes loads only the pages in view, and lands on a page at each zoom",
		{ tag: ["@functional", "@review"] },
		async ({ page }) => {
			const sizes = [[600, 800], [800, 500], [400, 1200]];
			const rows = Array.from({ length: 300 }, (_, index) => ({
				name: `page-${index + 1}`,
				source_document: run.sourceDocument,
				page_no: index + 1,
				image: `/e2e-page/${index + 1}.svg`,
				image_width: sizes[index % 3][0],
				image_height: sizes[index % 3][1],
			}));
			const images: string[] = [];
			await page.route("**/e2e-page/*.svg", (route) => {
				images.push(route.request().url());
				return route.fulfill({
					contentType: "image/svg+xml",
					body: '<svg xmlns="http://www.w3.org/2000/svg" width="6" height="8"/>',
				});
			});
			let fail = true;
			await page.route(/document\/Source(%20|\+| )Page\?/, (route) =>
				fail
					? route.fulfill({ status: 500, json: { errors: [] } })
					: route.fulfill({ json: { data: rows, has_next_page: false } }),
			);

			await page.goto(`/wikify/import/${run.import}/wiki?pdf=150`);
			const pdf = page.getByRole("region", { name: "Source PDF" });
			await expect(pdf.getByText("Could not load the PDF pages")).toBeVisible();
			await expect(pdf.getByText("No pages yet.")).toHaveCount(0);
			fail = false;
			await pdf.getByRole("button", { name: "Try again" }).click();

			const list = pdf.getByRole("group", { name: "PDF pages" });
			const offset = async (pageNo: number) => {
				const box = await list.locator(`[data-page="${pageNo}"]`).boundingBox();
				return box ? Math.round(box.y - (await list.boundingBox()).y) : null;
			};
			await expect(pdf.getByRole("button", { name: "150 of 300" })).toBeVisible();
			await expect(pdf.getByAltText("PDF page 150", { exact: true })).toBeVisible();
			await expect.poll(() => offset(150)).toBe(16);
			expect(images.length).toBeLessThan(15);
			expect(await list.locator("[data-page]").count()).toBeLessThan(15);

			for (const zoom of ["125%", "150%", "200%"]) {
				await pdf.getByRole("button", { name: "Zoom in" }).click();
				await expect(pdf.getByText(zoom, { exact: true })).toBeVisible();
				await expect.poll(() => offset(150)).toBe(16);
			}
			await pdf.getByRole("button", { name: /^Fit width/ }).click();

			await pdf.getByRole("button", { name: "150 of 300" }).click();
			const jump = pdf.getByLabel("Go to page");
			await jump.fill("301");
			await jump.press("Enter");
			await expect(pdf.getByRole("alert")).toHaveText("Enter a page from 1 to 300.");
			await jump.fill("272");
			await jump.press("Enter");
			await expect(pdf.getByRole("button", { name: "272 of 300" })).toBeFocused();
			await expect.poll(() => offset(272)).toBe(16);

			await page.route("**/wikify.api.wiki.get_source_page_text*", (route) =>
				route.fulfill({
					json: { data: `Text of ${new URL(route.request().url()).searchParams.get("page_no")}` },
				}),
			);
			await pdf.getByRole("button", { name: "Show page text" }).click();
			await expect(pdf.getByText("Text of 272", { exact: true })).toBeVisible();
		},
	);

	test(
		"R-15 a page is renamed, moved by keyboard, menu and drag, and a refused move puts the tree back",
		{ tag: ["@functional", "@review"] },
		async ({ page, api }) => {
			const all = await wikiPages(api, run.wikiSpace);
			const target = (await leafPages(api)).findLast((leaf) =>
				all.some((group) => group.name === leaf.parent_wiki_document),
			);
			const title = `Renamed ${Date.now()}`;
			const route = () => api.getValue("Wiki Document", target.name, "route");
			const address = await route();
			await page.goto(`/wikify/import/${run.import}/wiki`);
			const tree = page.getByRole("tree", { name: "Wiki pages" });
			const row = tree.locator(`[data-page="${target.name}"]`);
			const parent = () => api.getValue("Wiki Document", target.name, "parent_wiki_document");
			const menu = async (item: string) => {
				await row.hover();
				await row.getByRole("button", { name: /^Actions for/ }).click();
				await page.getByRole("menuitem", { name: item }).click();
			};

			await menu("Rename");
			const dialog = page.getByRole("dialog");
			await dialog.getByLabel("Title").fill(title);
			await dialog.getByRole("button", { name: "Rename" }).click();
			await expect(row).toContainText(title);
			expect(await route()).toBe(address);

			await menu("Move to…");
			await dialog.getByRole("combobox").click();
			await page.getByRole("option", { name: "Top level" }).click();
			await dialog.getByRole("button", { name: "Move", exact: true }).click();
			await expect(row).toHaveAttribute("aria-level", "1");
			await expect.poll(parent).not.toBe(target.parent_wiki_document);

			const place = Number(await row.getAttribute("aria-posinset"));
			await row.focus();
			await page.keyboard.press("Alt+ArrowUp");
			await expect(row).toHaveAttribute("aria-posinset", String(place - 1));
			await expect(row).toBeFocused();

			const group = tree.locator(`[data-page="${target.parent_wiki_document}"]`);
			await row.hover();
			await page.mouse.down();
			await group.hover();
			await page.mouse.up();
			await expect.poll(parent).toBe(target.parent_wiki_document);
			await expect(row).toHaveAttribute("aria-level", "2");

			await page.route("**/wikify.api.page_edits.move", (route) =>
				route.fulfill({
					status: 417,
					json: { errors: [{ type: "ValidationError", message: "Refused for the test" }] },
				}),
			);
			const before = await row.getAttribute("aria-posinset");
			await row.focus();
			await page.keyboard.press("Alt+ArrowUp");
			await expect(page.getByText("Refused for the test")).toBeVisible();
			await expect(row).toHaveAttribute("aria-posinset", before);

			await page.goto(`/wikify/import/${run.import}/activity`);
			const edits = page.getByRole("region", { name: "Edited the wiki" }).last();
			await expect(edits.getByText(`Renamed '${target.title}' to '${title}'`)).toBeVisible();
		},
	);

	test(
		"R-16 page text is edited in place, unsaved text is not lost silently, and a newer version is not overwritten",
		{ tag: ["@functional", "@review"] },
		async ({ page, api }) => {
			const [target, other] = await leafPages(api);
			const content = () => api.getValue("Wiki Document", target.name, "content");
			await page.goto(`/wikify/import/${run.import}/wiki?page=${target.name}`);
			await page.getByRole("button", { name: "Edit text" }).click();
			const box = page.getByLabel(`Markdown of ${target.title}`);
			const save = page.getByRole("button", { name: "Save", exact: true });
			await expect(box).toBeFocused();
			await expect(save).toBeDisabled();

			await box.fill("First version by hand");
			await page.locator(`[data-page="${other.name}"]`).click();
			const question = page.getByRole("dialog", { name: "Discard your changes?" });
			await question.getByRole("button", { name: "Keep editing" }).click();
			await expect(box).toHaveValue("First version by hand");
			await box.press("Control+s");
			await expect(page.locator(".wiki-page-body")).toHaveText("First version by hand");
			expect(await content()).toBe("First version by hand");

			await page.getByRole("button", { name: "Edit text" }).click();
			await box.fill("Mine");
			await api.setValue("Wiki Document", target.name, { content: "Theirs" });
			await save.click();
			await expect(page.getByText("This page changed while you were editing")).toBeVisible();
			expect(await content()).toBe("Theirs");
			await expect(box).toHaveValue("Mine");
			await page.getByRole("button", { name: "Keep my text" }).click();
			await save.click();
			await expect.poll(content).toBe("Mine");
		},
	);

	test.describe("narrow", () => {
		test.use({ viewport: { width: 390, height: 844 } });

		test(
			"R-12 at phone width Show PDF covers the wiki with the PDF at the spot's page and highlight, and Show wiki or Back returns to the same place",
			{ tag: ["@functional", "@review", "@mobile"] },
			async ({ page, api }) => {
				const target = (await leafPages(api)).at(-1);
				const spot = await breakTable(api, target);
				const issue = (await review(api)).issues.find((found: { id: string }) => found.id === spot);
				expect(issue.first_page).toBeGreaterThan(1);
				// Only a spot about a table or a figure has a region, and not every parse leaves one.
				await page.route("**/wikify.api.review.get_issue*", async (route) => {
					const response = await route.fetch();
					const body = await response.json();
					body.data.regions = [{ label: "Table", box: [0.1, 0.8, 0.9, 0.95] }];
					await route.fulfill({ response, json: body });
				});
				const sourcePageCalls: string[] = [];
				page.on("request", (request) => {
					if (decodeURIComponent(request.url()).includes("Source Page")) sourcePageCalls.push(request.url());
				});

				const pdf = page.getByRole("region", { name: "Source PDF" });
				const article = page.locator("article");
				const scrolled = () => article.evaluate((el) => el.scrollTop);
				const pdfAt = (pageNo: number) => pdf.getByRole("button", { name: new RegExp(`^${pageNo} of \\d+$`) });

				// Shorter than a PDF page, so the region starts below the fold.
				await page.setViewportSize({ width: 390, height: 660 });
				await page.goto(`/wikify/import/${run.import}/wiki?page=${target.name}&spot=${spot}`);
				await expect(article.getByRole("heading", { level: 1 })).toHaveText(target.title);
				await expect(page.getByRole("group", { name: "Selected spot" }).getByRole("heading")).toBeVisible();
				await expect(page.locator(".wikify-change").first()).toBeVisible();
				const tray = await page.getByRole("region", { name: "Review spots" }).boundingBox();
				expect([tray.x, tray.width]).toEqual([0, 390]);
				await expect(page.getByRole("button", { name: /^Move the tray/ })).toHaveCount(0);
				await article.evaluate((el) => (el.scrollTop = 120));
				const place = await scrolled();
				expect(place).toBeGreaterThan(0);
				expect(sourcePageCalls).toHaveLength(0);

				await page.getByRole("button", { name: "Show PDF" }).click();
				await expect(pdfAt(issue.first_page)).toBeVisible();
				await expect(pdf.locator(".region")).toBeInViewport({ ratio: 1 });
				await expect(pdf.locator(".region").getByText("Table", { exact: true })).toBeVisible();
				await pdf.getByRole("button", { name: "Previous page" }).click();
				await expect(pdfAt(issue.first_page - 1)).toBeVisible();
				await expect(pdf.getByAltText(`PDF page ${issue.first_page - 1}`)).toBeInViewport({ ratio: 0.7 });
				await expect(page).toHaveURL(new RegExp(`pdf=${issue.first_page - 1}`));

				await pdf.getByRole("button", { name: "Show wiki" }).click();
				await expect(pdf).toBeHidden();
				await expect(page).not.toHaveURL(/pdf=/);
				expect(await scrolled()).toBe(place);

				await page.getByRole("button", { name: "Show PDF" }).click();
				await expect(pdfAt(issue.first_page - 1)).toBeVisible();
				await page.goBack();
				await expect(pdf).toBeHidden();
				expect(await scrolled()).toBe(place);
				expect(sourcePageCalls).toHaveLength(1);
			},
		);
	});

	test(
		"R-04 publish stops when its check fails, then names the space and blocking spots, and the queue turns read-only",
		{ tag: ["@functional", "@review", "@publish"] },
		async ({ page, api }) => {
			const [target] = await leafPages(api);
			await breakTable(api, { ...target, content: await api.getValue("Wiki Document", target.name, "content") });
			const blocks = (await review(api)).summary.blocks;
			expect(blocks).toBeGreaterThan(0);

			await page.goto(`/wikify/import/${run.import}/wiki`);
			const publish = page.getByRole("button", { name: "Publish", exact: true });
			const dialog = page.getByRole("dialog");
			await expect(publish).toBeVisible();

			const checks = /wikify\.api\.(review\.get_review|imports\.get_publish_summary)/;
			await page.route(checks, (route) => route.fulfill({ status: 500, json: { errors: [] } }));
			await publish.click();
			await expect(page.getByText(/Nothing was published/)).toBeVisible();
			await expect(dialog).toHaveCount(0);
			await page.unroute(checks);

			await publish.click();
			await expect(dialog.getByText(/^Publish with \d+ spots? still blocking\?$/)).toBeVisible();
			await expect(dialog).toContainText(NAME);
			await expect(dialog).toContainText("Everyone who can log in to this site");
			await expect(dialog).toContainText(`(${blocks} blocking)`);
			await dialog.getByRole("button", { name: "Publish anyway" }).click();
			await expect(page.getByRole("button", { name: "Open wiki" })).toBeVisible();

			await waitForImport(api, run.import, "Published", 60_000);
			expect(await api.getValue("Wiki Space", run.wikiSpace, "is_published")).toBe(1);
			await expect(page.locator("header").getByText("Published", { exact: true })).toBeVisible();
			await expect(page.getByRole("region", { name: "Review spots" })).toHaveCount(0);
			await expect(page.getByRole("button", { name: /^Review page \d+$/ })).toHaveCount(0);
			await expect(page.getByRole("tree", { name: "Wiki pages" }).locator("[data-spots]")).toHaveCount(0);
			await expect(page.getByRole("link", { name: "Open wiki" })).toBeVisible();
		},
	);

	test(
		"R-05 old review, pdf and tree links land on the Pages tab",
		{ tag: ["@functional", "@review"] },
		async ({ page, api }) => {
			const [issue] = (await review(api)).issues;
			await page.goto(`/wikify/import/${run.import}/review?item=${issue.id}`);
			await expect(page).toHaveURL(new RegExp(`/import/${run.import}/wiki\\?spot=`));
			expect(new URL(page.url()).searchParams.get("spot")).toBe(issue.id);

			await page.goto(`/wikify/import/${run.import}/pdf`);
			await expect(page).toHaveURL(new RegExp(`/import/${run.import}/wiki$`));
			await page.goto(`/wikify/import/${run.import}/tree`);
			await expect(page).toHaveURL(new RegExp(`/import/${run.import}/wiki$`));
		},
	);

	test(
		"R-11 a wiki page cannot run a script or cover the app, and an embed in it stays",
		{ tag: ["@functional", "@review"] },
		async ({ page, api }) => {
			const [target] = await leafPages(api);
			const html = `<img src="missing" onerror="window.scriptRan = true">
				<details open ontoggle="window.scriptRan = true">Notes</details>
				<iframe src="https://embed.example/video" sandbox></iframe>
				<iframe srcdoc="<script>parent.scriptRan = true</script>"></iframe>
				<a href="javascript:window.scriptRan = true">Open</a>
				<a href="https://example.com" target="_blank">Site</a>
				<p>https://example.com/${"long".repeat(200)}</p>
				<button popovertarget="popup">Popup</button><button commandfor="modal" command="show-modal">Modal</button>
				<div id="popup" popover>Fake login</div><dialog id="modal">Fake login</dialog>
				<div style="position: fixed; inset: 0; pointer-events: none">Cover</div>`;
			await page.route("https://embed.example/**", (route) => route.fulfill({ body: "Video" }));
			// Wiki 3.7 and up sanitizes on the server, so the page is answered here as Wiki 3.0 to 3.6 render it.
			await page.route(/wikify\.api\.wiki\.render_wiki_page/, async (route) => {
				const response = await route.fetch();
				const { data } = await response.json();
				await route.fulfill({ response, json: { data: { ...data, html } } });
			});

			await page.goto(`/wikify/import/${run.import}/wiki?page=${target.name}`);
			const body = page.locator(".wiki-page-body");
			const embed = body.locator("iframe").first();
			await expect(embed).toHaveAttribute("src", "https://embed.example/video");
			await expect(embed).toHaveAttribute("sandbox");
			const article = page.locator("article");
			expect(await article.evaluate((pane) => pane.scrollWidth > pane.clientWidth)).toBe(true);
			const pane = await article.boundingBox();
			const cover = await body.getByText("Cover").boundingBox();
			expect(cover.x).toBeGreaterThanOrEqual(pane.x);
			expect(cover.y).toBeGreaterThanOrEqual(pane.y);
			expect(cover.x + cover.width).toBeLessThanOrEqual(pane.x + pane.width);
			expect(cover.y + cover.height).toBeLessThanOrEqual(pane.y + pane.height);
			await body.getByRole("button", { name: "Popup" }).click();
			await body.getByRole("button", { name: "Modal" }).click();
			await expect(page.locator(":popover-open, dialog:modal")).toHaveCount(0);
			await body.getByText("Open", { exact: true }).click();
			expect(await page.evaluate(() => "scriptRan" in window)).toBe(false);
			await expect(body.getByRole("link", { name: "Site" })).toHaveAttribute("rel", /noopener/);
			await expect(body.locator("[onerror], [ontoggle], [srcdoc], [href^=javascript]")).toHaveCount(0);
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
