import { env, PREFIX } from "../helpers/env";
import { writePdfs } from "../helpers/pdf";
import { expect, test } from "../helpers/test";
import { pickInDialog } from "../helpers/upload";
import { waitFor } from "../helpers/wait";
import {
	cloneImport,
	createProject,
	pageRows,
	textPage,
	waitForImport,
	wikiPages,
} from "../helpers/wikify";

const stamp = Date.now();
const NAME = `${PREFIX} smoke ${stamp}`;
// One background worker serves every agent's parses and jobs, so queues can be long.
const QUEUE_TIMEOUT = 1_800_000;

const run = {
	project: "",
	upload: "",
	import: "",
	sourceDocument: "",
	wikiSpace: "",
	page: "",
	pageTitle: "",
};

test.describe("smoke", () => {
	test.describe.configure({ mode: "serial" });

	test.describe("login", () => {
		test.use({ storageState: { cookies: [], origins: [] } });

		test(
			"S-01 open /wikify and log in",
			{ tag: ["@smoke", "@sanity"] },
			async ({ page }) => {
				// Uncaught errors only, as `agent-browser errors` in the case: the SPA also opens frappe-ui's default
				// socket on port 9000, which fails on this bench (socketio_port 9012) and logs a resource error.
				const errors: string[] = [];
				page.on("pageerror", (error) => errors.push(error.message));
				await page.goto("/wikify");
				await expect(page).toHaveURL(/\/login\?redirect-to=(%2F|\/)wikify/);
				await page.getByRole("textbox", { name: "Email" }).fill(env.user);
				await page.getByLabel("Password", { exact: true }).fill(env.password);
				await page.getByRole("button", { name: "Continue" }).click();
				await expect(page).toHaveURL(/\/wikify/);

				await page.getByRole("link", { name: "Projects" }).click();
				await expect(page).toHaveURL(/\/wikify\/projects$/);
				await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
				// The list renders only the rows in view, so search first.
				await page.getByPlaceholder("Search projects").fill("Uncategorized");
				await expect(page.getByRole("row", { name: /^Uncategorized/ })).toBeVisible();
				expect(errors).toEqual([]);
			},
		);
	});

	test(
		"S-02 upload a PDF into a new project and parse it",
		{ tag: ["@smoke", "@upload"] },
		async ({ page, api }, testInfo) => {
			test.setTimeout(QUEUE_TIMEOUT + 300_000);
			const uploadName = `${NAME} upload`;
			const [pdf] = writePdfs(testInfo.outputPath("pdfs"), [uploadName]);
			await page.goto("/wikify/");
			await page.getByRole("button", { name: "New Project" }).first().click();
			const projectDialog = page.getByRole("dialog");
			await projectDialog.getByLabel("Project name").fill(uploadName);
			await projectDialog.getByRole("button", { name: "Create" }).click();
			await expect(page).toHaveURL(/\/wikify\/project\/PRJ-[\d-]+$/);
			const project = decodeURIComponent(page.url().split("/").pop()!);

			await page.getByRole("button", { name: "New Document" }).first().click();
			const dialog = page.getByRole("dialog");
			await pickInDialog(page, pdf);
			await dialog.getByLabel("Title").fill(uploadName);
			await dialog.getByRole("button", { name: "Upload", exact: true }).click();
			await expect(page).toHaveURL(/\/wikify\/import\/IMP-[\d-]+$/);
			run.upload = decodeURIComponent(page.url().split("/").pop()!);
			await expect(page.getByRole("heading", { name: uploadName })).toBeVisible();

			const imp = await waitForImport(api, run.upload, "In Review", QUEUE_TIMEOUT);
			expect(imp.error).toBeFalsy();
			expect(
				await api.getValue("Wikify Import", run.upload, ["project", "import_title", "page_count"]),
			).toEqual({ project, import_title: uploadName, page_count: 1 });
			expect(await pageRows(api, imp.source_document)).toHaveLength(1);
			expect(imp.wiki_space).toBeTruthy();
		},
	);

	test(
		"S-03 Pages tab shows the review tray beside the PDF",
		{ tag: ["@smoke", "@review"] },
		async ({ page, api, fixture }) => {
			run.project = await createProject(api, NAME);
			({
				import: run.import,
				sourceDocument: run.sourceDocument,
				wikiSpace: run.wikiSpace,
			} = await cloneImport(api, fixture.source.import, { title: NAME, project: run.project }));
			const pageCount = await api.getValue("Wikify Import", run.import, "page_count");

			await page.goto(`/wikify/import/${run.import}`);
			await expect(page).toHaveURL(new RegExp(`/wikify/import/${run.import}(/wiki)?$`));
			await expect(page.getByText("In Review", { exact: true }).first()).toBeVisible();
			await expect(page.getByRole("region", { name: "Review spots" })).toBeVisible();
			await expect(page.getByText(`1 of ${pageCount}`, { exact: true })).toBeVisible();
			await page.getByRole("button", { name: "Next page" }).click();
			await expect(page.getByText(`2 of ${pageCount}`, { exact: true })).toBeVisible();
		},
	);

	test(
		"S-04 Pages tab shows the unpublished draft",
		{ tag: ["@smoke", "@wiki"] },
		async ({ page, api }) => {
			const pages = await wikiPages(api, run.wikiSpace);
			expect(pages.length).toBeGreaterThan(1);
			expect(pages.every((row) => row.is_published === 0)).toBe(true);
			const leaf = await textPage(api, run.wikiSpace);
			run.page = leaf.name;
			run.pageTitle = leaf.title;

			await page.goto(`/wikify/import/${run.import}/wiki`);
			await expect(page.getByRole("banner").getByText("In Review", { exact: true })).toBeVisible();
			const nav = page.getByRole("navigation", { name: "Wiki pages" });
			await nav.getByText(leaf.title, { exact: true }).click();
			await expect(page).toHaveURL(new RegExp(`page=${leaf.name}`));
			await expect(page.getByRole("heading", { level: 1, name: leaf.title })).toBeVisible();
			const start = await api.getValue("Source Section", { wiki_document: leaf.name }, "page_start");
			await expect(page.getByRole("button", { name: new RegExp(`^${start} of \\d+$`) })).toBeVisible();
			await expect(page.getByRole("link", { name: "Open in Wiki" })).toHaveAttribute(
				"href",
				`/wiki-app/spaces/${run.wikiSpace}/page/${leaf.name}`,
			);
		},
	);

	test("S-05 the old Logs link opens Activity, which tells the import in plain words", { tag: ["@smoke"] }, async ({ page }) => {
		await page.goto(`/wikify/import/${run.import}/logs`);
		await expect(page).toHaveURL(new RegExp(`/import/${run.import}/activity$`));
		await expect(page.getByText(/^Built the wiki( again)?$/).first()).toBeVisible();
		await expect(page.getByText("Reading quality", { exact: true })).toBeVisible();

		await page.getByRole("button", { name: "More actions" }).click();
		await page.getByRole("menuitem", { name: "Raw log" }).click();
		await expect(page.getByRole("dialog", { name: "Raw log" }).getByText(/Draft wiki built: \d+ pages/)).toBeVisible();
	});

	// Kept in the serial chain: S-07 needs this import unpublished, and a retry of a serial group would
	// re-run the whole journey. So the test re-sends the prompt once if the model skipped the rename.
	test(
		"S-06 the Wikify agent in Flow renames a wiki page, the Pages tab updates without a reload",
		{ tag: ["@smoke", "@agent", "@llm"] },
		async ({ page, api }) => {
			test.setTimeout(2 * QUEUE_TIMEOUT);
			const newTitle = `${NAME} renamed by agent`;
			const prompt = `In import ${run.import}, rename the wiki page "${run.pageTitle}" to "${newTitle}"`;

			await page.goto(`/wikify/import/${run.import}/wiki?page=${run.page}`);
			await page.evaluate(() => ((window as any).__noReload = "smoke"));
			await page.locator("nav").getByText("Flow", { exact: true }).click();
			await expect(page.locator("flow-launcher .panel")).not.toHaveAttribute("inert");

			const session = await api.call("frappe.flow.api.create_session", { agent: "wikify/Wikify" });
			try {
				for (let attempt = 1; attempt <= 2; attempt++) {
					await api.call("frappe.flow.api.run", { session: session.name, message: prompt });
					await waitFor(
						() => api.call("frappe.flow.api.session", { session: session.name }),
						(found) => !["Running", "Paused"].includes(found.runs.at(-1).status),
						{ timeout: QUEUE_TIMEOUT, label: "Flow run" },
					);
					if ((await api.getValue("Wiki Document", run.page, "title")) === newTitle) break;
				}
			} finally {
				await api.call("frappe.flow.api.delete_session", { session: session.name });
			}

			await expect(
				page.getByRole("navigation", { name: "Wiki pages" }).getByText(newTitle, { exact: true }),
			).toBeVisible();
			expect(await page.evaluate(() => (window as any).__noReload)).toBe("smoke");
			run.pageTitle = newTitle;
		},
	);

	test("S-07 publish the wiki", { tag: ["@smoke", "@publish"] }, async ({ page, api }) => {
		test.setTimeout(QUEUE_TIMEOUT);
		const blocking = (await api.call("wikify.api.review.get_review", { import_name: run.import }))
			.summary.blocks;
		await page.goto(`/wikify/import/${run.import}/wiki`);
		await page.getByRole("button", { name: "Publish", exact: true }).click();
		const dialog = page.getByRole("dialog");
		await dialog
			.getByRole("button", { name: blocking ? "Publish anyway" : "Publish", exact: true })
			.click();
		await expect(dialog).toBeHidden();

		const imp = await waitForImport(api, run.import, "Published", 60_000);
		expect(imp.error).toBeFalsy();
		expect(await api.getValue("Wiki Space", run.wikiSpace, "is_published")).toBe(1);
		expect((await wikiPages(api, run.wikiSpace)).every((row) => row.is_published === 1)).toBe(true);
		await expect(page.getByRole("banner").getByText("Published", { exact: true })).toBeVisible();

		const route = await api.getValue("Wiki Document", run.page, "route");
		await page.goto(`/${route}`);
		await expect(
			page.getByRole("main").getByRole("heading", { level: 1, name: run.pageTitle }),
		).toBeVisible();
	});
});
