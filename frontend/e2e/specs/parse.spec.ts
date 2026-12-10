import type { Api } from "../helpers/api";
import { PREFIX, WHAT_IS_WIKIFY_PDF } from "../helpers/env";
import { writePdfs } from "../helpers/pdf";
import { expect, test } from "../helpers/test";
import { waitFor, waitForValue } from "../helpers/wait";
import { uploadFile } from "../helpers/upload";
import { createProject, PARSE_TIMEOUT, startImport, waitForImport } from "../helpers/wikify";

const AREA_PREFIX = `${PREFIX} parse ${Date.now()}`;
const ACTIVE = ["Processing"];
// One worker serves every queue on the bench, so a parse can sit Queued for many minutes first.
const QUEUE_WAIT = 1_200_000;

async function logEntries(api: Api, importName: string) {
	return api.getList<{ name: string; idx_seq: number; stage: string; message: string }>(
		"Import Log Entry",
		{
			filters: { import: importName },
			fields: ["name", "idx_seq", "stage", "message"],
			orderBy: "idx_seq asc",
		},
	);
}

test.describe("parse", () => {
	test(
		"F-PARSE-01 stage label, Pages and Running for follow a running parse",
		{
			tag: ["@functional", "@parse"],
			annotation: { type: "issue", description: "https://github.com/bwhtech/wikify/issues/48" },
		},
		async ({ page, api }) => {
			test.setTimeout(QUEUE_WAIT + 2 * PARSE_TIMEOUT);
			const projectName = `${AREA_PREFIX} watch`;
			const project = await createProject(api, projectName);
			const title = `${AREA_PREFIX} watch`;

			await page.goto(`/wikify/project/${project}`);
			await page.getByRole("button", { name: "New Document" }).first().click();
			const dialog = page.getByRole("dialog");
			const chooser = page.waitForEvent("filechooser");
			await dialog.getByRole("button", { name: "Choose PDFs" }).click();
			await (await chooser).setFiles(WHAT_IS_WIKIFY_PDF);
			await dialog.getByLabel("Title").fill(title);
			await dialog.getByRole("button", { name: "Upload", exact: true }).click();

			await expect(page).toHaveURL(/\/wikify\/import\/IMP-[\d-]+$/);
			const importName = decodeURIComponent(page.url().split("/").pop()!);
			await expect(page.getByRole("heading", { name: title })).toBeVisible();
			const labelAtLoad = await api.getValue("Wikify Import", importName, "stage_label");

			await waitFor(
				() => api.getValue("Wikify Import", importName, ["status", "stage_label"]),
				(row) =>
					row.status === "Processing" && !!row.stage_label && row.stage_label !== labelAtLoad,
				{
					timeout: QUEUE_WAIT + PARSE_TIMEOUT,
					interval: 1_000,
					label: "stage label moved past its value at load",
				},
			);
			await expect
				.poll(
					async () => {
						const label = await api.getValue("Wikify Import", importName, "stage_label");
						return (await page.getByRole("list").getByText(label, { exact: true }).isVisible())
							? "shown"
							: `"${label}" not shown`;
					},
					{ message: "progress card stage label follows the DB", timeout: 20_000 },
				)
				.toBe("shown");

			await page.getByRole("tab", { name: "Activity" }).click();
			expect(await api.getValue("Wikify Import", importName, "status")).toBe("Processing");
			const elapsed = page
				.getByText(/^(Running for|Processing time)$/)
				.locator("xpath=following-sibling::p");
			await expect(elapsed).not.toHaveText("—");

			const done = await waitForImport(api, importName, "In Review");
			expect(done.stage_label).toBe("Ready for review");
			expect(done.wiki_space).toBeTruthy();
			expect(
				await api.getValue("Wikify Import", importName, ["stage_progress", "page_count"]),
			).toEqual({
				stage_progress: 100,
				page_count: 6,
			});
			await expect(
				page.getByText("Pages", { exact: true }).locator("xpath=following-sibling::p"),
			).toHaveText("6");
		},
	);

	test(
		"F-PARSE-02 Activity tab follows the parse live, and the raw log keeps the exact lines",
		{ tag: ["@functional", "@parse"] },
		async ({ page, api }) => {
			test.setTimeout(QUEUE_WAIT + 2 * PARSE_TIMEOUT);
			const project = await createProject(api, `${AREA_PREFIX} logs`);
			const title = `${AREA_PREFIX} logs`;
			const importName = await startImport(api, { title, project, pdf: WHAT_IS_WIKIFY_PDF });

			await page.goto(`/wikify/import/${importName}`);
			await page.getByRole("tab", { name: "Activity" }).click();
			const panel = page.getByRole("tabpanel", { name: "Activity" });
			const run = panel.getByRole("region", { name: "Imported the PDF" });
			await expect(run).toBeVisible({ timeout: QUEUE_WAIT });
			expect(ACTIVE).toContain(await api.getValue("Wikify Import", importName, "status"));
			await expect(run.getByText(/^(Page|Section) \d+ of \d+/)).toBeVisible({ timeout: PARSE_TIMEOUT });

			await waitForValue(api, "Wikify Import", importName, "status", "In Review", {
				timeout: PARSE_TIMEOUT,
				interval: 5_000,
			});
			await expect(run.getByText("Read 6 pages", { exact: true })).toBeVisible();
			await expect(run.getByText("Built the wiki", { exact: true })).toBeVisible();
			for (const word of ["vlm", "baseline", "dual-pass", "Δ"]) await expect(panel).not.toContainText(word);

			await panel.getByRole("button", { name: "Raw log" }).click();
			const dialog = page.getByRole("dialog", { name: "Raw log" });
			const entries = await logEntries(api, importName);
			await expect(dialog.getByText(`Starting parse of ${title}`, { exact: true })).toBeVisible();
			await expect(dialog.getByText(/^Page 1\/6 \(\w+\) — /)).toBeVisible();
			const text = await dialog.innerText();
			expect(text.indexOf(entries[entries.length - 1].message), "newest line first").toBeLessThan(
				text.indexOf(`Starting parse of ${title}`),
			);
		},
	);

	test(
		"F-PARSE-06 parse a 398-page PDF to In Review",
		{
			tag: ["@functional", "@parse"],
			annotation: { type: "issue", description: "https://github.com/bwhtech/wikify/issues/22" },
		},
		async () => {
			test.fixme(
				true,
				"no public 400-page PDF in the suite; #22 (the 1 h job timeout) is fixed, so this needs only a large CC-licensed fixture",
			);
		},
	);

	test.describe("retry a failed import", () => {
		const RETRY_PREFIX = `${PREFIX} parse retry ${Date.now()}`;
		let project: string;

		test.beforeAll(async ({ api }) => {
			project = await createProject(api, RETRY_PREFIX);
		});

		async function failedImport(api: Api, title: string): Promise<string> {
			const pdf = await uploadFile(api, WHAT_IS_WIKIFY_PDF);
			const imp = await api.call("frappe.client.insert", {
				doc: {
					doctype: "Wikify Import",
					import_title: title,
					project,
					pdf,
					status: "Failed",
					error: "The background job stopped before finishing.",
				},
			});
			return imp.name;
		}

		test(
			"F-PARSE-07 Retry parses a failed import again and lands in review",
			{ tag: ["@functional", "@parse"] },
			async ({ page, api }) => {
				test.setTimeout(QUEUE_WAIT + 2 * PARSE_TIMEOUT);
				const title = `${RETRY_PREFIX} retry`;
				const importName = await failedImport(api, title);
				await page.goto(`/wikify/import/${importName}`);
				await expect(page.getByText("The import stopped before it finished")).toBeVisible();
				await expect(page.getByRole("button", { name: "Retry", exact: true })).toHaveCount(2);

				await page.getByRole("button", { name: "Retry", exact: true }).first().click();
				await expect(page.getByText(/^(Waiting to start|Building the wiki draft)$/)).toBeVisible();
				expect(await api.getValue("Wikify Import", importName, "error")).toBeFalsy();

				const done = await waitForImport(api, importName, "In Review", QUEUE_WAIT + PARSE_TIMEOUT);
				expect(done.wiki_space).toBeTruthy();
				await expect(page.getByRole("region", { name: "Review spots" })).toBeVisible({
					timeout: 30_000,
				});
			},
		);

		test(
			"F-PARSE-08 Retry is refused for an import that did not fail",
			{ tag: ["@negative", "@parse"] },
			async ({ page, api, fixture }) => {
				await expect(
					api.call("wikify.api.imports.retry", { import_name: fixture.review.import }),
				).rejects.toThrow(/Only a failed import can be retried/);
				await page.goto(`/wikify/import/${fixture.review.import}`);
				await expect(page.getByRole("button", { name: "Publish", exact: true })).toBeVisible();
				await expect(page.getByRole("button", { name: "Retry", exact: true })).toHaveCount(0);
			},
		);
	});

	test.describe("PR #131 short pdfs keep their first section", () => {
		const PR_PREFIX = `${PREFIX} parse W131 ${Date.now()}`;

		test(
			"W131-1 a one-page memo of unnumbered headings imports with its text",
			{ tag: ["@functional", "@parse"] },
			async ({ api }, testInfo) => {
				test.setTimeout(QUEUE_WAIT + PARSE_TIMEOUT + 60_000);
				const project = await createProject(api, PR_PREFIX);
				const [pdf] = writePdfs(
					testInfo.outputPath("pdfs"),
					[`${PR_PREFIX} memo`],
					[
						"Purpose",
						"This memo explains the quarterly budget review process for the team.",
						"Schedule",
						"The review meets on the first Monday of every quarter at nine.",
					],
				);
				const importName = await startImport(api, { title: `${PR_PREFIX} memo`, project, pdf });

				const done = await waitForImport(
					api,
					importName,
					["Review", "Failed"],
					QUEUE_WAIT + PARSE_TIMEOUT,
				);
				expect(done.error).toBeFalsy();
				expect(done.status).toBe("Review");

				const sections = await sectionRows(api, done.source_document);
				expect(sections.length).toBeGreaterThan(0);
				expect(sections.map((row) => row.markdown).join("\n")).toContain("quarterly budget review");
			},
		);
	});

	test.describe("PR #132 page labels are stripped from imported text", () => {
		const PR_PREFIX = `${PREFIX} parse W132 ${Date.now()}`;

		test(
			"W132-1 a Page N label at the page edge does not reach the section text",
			{ tag: ["@functional", "@parse"] },
			async ({ api }, testInfo) => {
				test.setTimeout(QUEUE_WAIT + PARSE_TIMEOUT + 60_000);
				const project = await createProject(api, PR_PREFIX);
				const [pdf] = writePdfs(
					testInfo.outputPath("pdfs"),
					[`${PR_PREFIX} labelled`],
					[
						"Page 7",
						"Purpose",
						"This protocol explains how repeat prescriptions are authorised by the practice.",
					],
				);
				const importName = await startImport(api, {
					title: `${PR_PREFIX} labelled`,
					project,
					pdf,
				});

				const done = await waitForImport(
					api,
					importName,
					["Review", "Failed"],
					QUEUE_WAIT + PARSE_TIMEOUT,
				);
				expect(done.error).toBeFalsy();
				expect(done.status).toBe("Review");

				const text = (await sectionRows(api, done.source_document))
					.map((row) => row.markdown)
					.join("\n");
				expect(text).toContain("repeat prescriptions are authorised");
				expect(text).not.toMatch(/^\s*Page 7\s*$/m);
			},
		);
	});
});
