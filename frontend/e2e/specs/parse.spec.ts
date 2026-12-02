import type { Api } from "../helpers/api";
import { PREFIX, WHAT_IS_WIKIFY_PDF } from "../helpers/env";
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
		"F-PARSE-01 stage label, Pages and Started follow a running parse",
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
						return (await page.getByRole("banner").getByText(label, { exact: true }).isVisible())
							? "shown"
							: `"${label}" not shown`;
					},
					{ message: "header stage label follows the DB", timeout: 20_000 },
				)
				.toBe("shown");

			await page.getByRole("tab", { name: "Logs" }).click();
			expect(await api.getValue("Wikify Import", importName, "status")).toBe("Processing");
			const started = page
				.getByText("Started", { exact: true })
				.locator("xpath=following-sibling::p");
			await expect(started).not.toHaveText("—");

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
		"F-PARSE-02 Logs tab streams lines during parse",
		{ tag: ["@functional", "@parse"] },
		async ({ page, api }) => {
			test.setTimeout(QUEUE_WAIT + 2 * PARSE_TIMEOUT);
			const project = await createProject(api, `${AREA_PREFIX} logs`);
			const title = `${AREA_PREFIX} logs`;
			const importName = await startImport(api, { title, project, pdf: WHAT_IS_WIKIFY_PDF });

			await page.goto(`/wikify/import/${importName}`);
			await page.getByRole("tab", { name: "Logs" }).click();
			const panel = page.getByRole("tabpanel", { name: "Logs" });
			await expect(panel.getByText("Log", { exact: true })).toBeVisible();
			const seenAtLoad = new Set((await logEntries(api, importName)).map((entry) => entry.name));
			expect(ACTIVE).toContain(await api.getValue("Wikify Import", importName, "status"));

			const entries = await waitFor(
				() => logEntries(api, importName),
				(rows) =>
					rows.filter((row) => !seenAtLoad.has(row.name)).length >= 3 &&
					rows.some((row) => row.message.startsWith("Page ")),
				{
					timeout: QUEUE_WAIT + PARSE_TIMEOUT,
					interval: 2_000,
					label: "3 new log lines after page load",
				},
			);
			const fresh = entries.filter((entry) => !seenAtLoad.has(entry.name));
			for (const entry of fresh)
				await expect(panel.getByText(entry.message, { exact: true })).toBeVisible();
			await expect(panel.getByText(`Starting parse of ${title}`, { exact: true })).toBeVisible();
			await expect(panel.getByText(/^Page 1\/6 \(\w+\) — /)).toBeVisible();

			const text = await panel.innerText();
			expect(text.indexOf(fresh[fresh.length - 1].message), "newest line first").toBeLessThan(
				text.indexOf(`Starting parse of ${title}`),
			);

			await waitForValue(api, "Wikify Import", importName, "status", "In Review", {
				timeout: PARSE_TIMEOUT,
				interval: 5_000,
			});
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
				await expect(page.getByText("This document could not be processed")).toBeVisible();

				await page.getByRole("button", { name: "Retry", exact: true }).click();
				await expect(page.getByText("Building the wiki draft")).toBeVisible();
				expect(await api.getValue("Wikify Import", importName, "error")).toBeFalsy();

				const done = await waitForImport(api, importName, "In Review", QUEUE_WAIT + PARSE_TIMEOUT);
				expect(done.wiki_space).toBeTruthy();
				await expect(page.getByRole("heading", { name: "Review queue" })).toBeVisible({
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
});
