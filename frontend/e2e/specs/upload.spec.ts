import fs from "node:fs";
import path from "node:path";
import type { Page } from "@playwright/test";
import type { Api } from "../helpers/api";
import { PREFIX } from "../helpers/env";
import { writePdfs } from "../helpers/pdf";
import { expect, test } from "../helpers/test";
import { pickInDialog } from "../helpers/upload";
import { waitFor } from "../helpers/wait";
import { createProject, escapeRegExp } from "../helpers/wikify";

const AREA_PREFIX = `${PREFIX} upload ${Date.now()}`;
const STARTED = ["Processing", "In Review"];
// One worker serves every queue on the bench, so an import can sit Queued for many minutes.
const QUEUE_WAIT = 1_200_000;

async function projectImports(api: Api, project: string) {
	return api.getList("Wikify Import", {
		filters: { project },
		fields: ["name", "import_title", "status", "project"],
	});
}

async function dropFiles(
	page: Page,
	target: ReturnType<Page["getByText"]>,
	files: string[],
): Promise<void> {
	const dataTransfer = await page.evaluateHandle(
		(items) => {
			const transfer = new DataTransfer();
			for (const item of items) {
				const bytes = Uint8Array.from(atob(item.base64), (char) => char.charCodeAt(0));
				transfer.items.add(new File([bytes], item.name, { type: "application/pdf" }));
			}
			return transfer;
		},
		files.map((file) => ({
			name: path.basename(file),
			base64: fs.readFileSync(file).toString("base64"),
		})),
	);
	for (const type of ["dragenter", "dragover", "drop"])
		await target.dispatchEvent(type, { dataTransfer });
}

test.describe("upload", () => {
	test(
		"F-UP-06 create a project, upload into it",
		{ tag: ["@functional", "@upload", "@sanity"] },
		async ({ page, api }, testInfo) => {
			test.setTimeout(120_000);
			const projectName = `${AREA_PREFIX} project`;
			const [pdf] = writePdfs(testInfo.outputPath("pdfs"), [`${AREA_PREFIX} ui-01`]);

			await page.goto("/wikify/projects");
			await page.getByRole("button", { name: "New Project" }).first().click();
			const dialog = page.getByRole("dialog");
			await dialog.getByLabel("Project name").fill(projectName);
			await dialog.getByRole("button", { name: "Create" }).click();

			await expect(page).toHaveURL(/\/wikify\/project\/PRJ-[\d-]+$/);
			const project = decodeURIComponent(page.url().split("/").pop()!);
			await expect(page.getByText("No documents yet")).toBeVisible();
			await expect(page.getByRole("button", { name: "New Document" }).last()).toBeVisible();
			expect(
				await api.getValue("Wikify Project", project, ["project_name", "import_count"]),
			).toEqual({
				project_name: projectName,
				import_count: 0,
			});

			await page.getByRole("button", { name: "New Document" }).first().click();
			await pickInDialog(page, pdf);
			await page.getByRole("dialog").getByRole("button", { name: "Import", exact: true }).click();
			await expect(page).toHaveURL(/\/wikify\/import\/IMP-/);

			await page.goto("/wikify/projects");
			await page.getByPlaceholder("Search projects").fill(projectName);
			const card = page.getByRole("row", { name: new RegExp(escapeRegExp(projectName)) });
			await expect(card.locator(".tabular-nums")).toHaveText("1");
			await card.click();
			await expect(page).toHaveURL(new RegExp(`/wikify/project/${project}$`));
			await expect(
				page.getByRole("link", { name: new RegExp(escapeRegExp(`${AREA_PREFIX} ui-01`)) }),
			).toBeVisible();
			await waitFor(
				() => api.getValue("Wikify Project", project, "import_count"),
				(count) => count === 1,
				{ label: "import_count = 1" },
			);
		},
	);

	test(
		"F-UP-01 upload 1 file through the New Document dialog",
		{ tag: ["@functional", "@upload"] },
		async ({ page, api }, testInfo) => {
			test.setTimeout(QUEUE_WAIT + 60_000);
			const projectName = `${AREA_PREFIX} dialog`;
			const project = await createProject(api, projectName);
			const title = `${AREA_PREFIX} up-01`;
			const [pdf] = writePdfs(testInfo.outputPath("pdfs"), [title]);

			await page.goto(`/wikify/project/${project}`);
			await page.getByRole("button", { name: "New Document" }).first().click();
			const dialog = page.getByRole("dialog");
			await expect(dialog.getByText("New Document", { exact: true })).toBeVisible();

			await pickInDialog(page, pdf);
			await expect(dialog.getByText("New Document", { exact: true })).toBeVisible();
			await expect(dialog.getByLabel("Title")).toHaveValue(title);
			await dialog.getByRole("button", { name: "Import", exact: true }).click();

			await expect(page).toHaveURL(/\/wikify\/import\/IMP-[\d-]+\/wiki$/);
			const importName = decodeURIComponent(page.url().split("/").at(-2)!);
			await expect(page.getByRole("heading", { name: title })).toBeVisible();

			const rows = await api.getList("Wikify Import", {
				filters: { import_title: title },
				fields: ["name", "status", "project"],
			});
			expect(rows).toHaveLength(1);
			expect(rows[0]).toMatchObject({ name: importName, project });
			expect(STARTED).toContain(rows[0].status);
			await waitFor(
				() => api.getValue("Wikify Import", importName, ["status", "stage_label"]),
				(row) => row.status === "In Review" || row.stage_label !== "Queued",
				{ timeout: QUEUE_WAIT, interval: 5_000, label: `${importName} picked up by a worker` },
			);
		},
	);

	test(
		"F-UP-03 closing the dialog before the import takes the uploads back",
		{ tag: ["@functional", "@upload"] },
		async ({ page, api }, testInfo) => {
			const projectName = `${AREA_PREFIX} inline`;
			const names = ["up-05", "up-06"].map((suffix) => `${AREA_PREFIX} ${suffix}`);
			const files = writePdfs(testInfo.outputPath("pdfs"), names);
			const uploads = () =>
				api.getList("File", {
					filters: { file_name: ["in", names.map((name) => `${name}.pdf`)] },
				});

			await page.goto("/wikify/home");
			await page.getByRole("button", { name: "Upload PDF" }).first().click();
			const dialog = page.getByRole("dialog", { name: /New Document/ });
			await dialog.getByLabel("Project").click();
			await page.keyboard.type(projectName);
			await page.getByRole("option", { name: `Create “${projectName}”` }).click();
			await expect(dialog.getByLabel("Project")).toHaveText(projectName);

			await pickInDialog(page, files);
			await expect(dialog.getByText("2 PDFs ready")).toBeVisible();
			await expect(dialog.getByText(/^2 pages · /)).toBeVisible();
			await dialog.getByLabel(`Title of ${names[0]}.pdf`).fill("A new title");
			expect(await uploads()).toHaveLength(2);

			await dialog.getByRole("button", { name: "Close" }).click();
			const question = page.getByRole("dialog", { name: "Discard 2 PDFs?" });
			await question.getByRole("button", { name: "Keep" }).click();
			await expect(dialog.getByLabel(`Title of ${names[0]}.pdf`)).toHaveValue("A new title");
			await dialog.getByRole("button", { name: "Close" }).click();
			await question.getByRole("button", { name: "Discard" }).click();
			await expect(dialog).toBeHidden();
			await waitFor(uploads, (rows) => !rows.length, { label: "uploads deleted" });
		},
	);

	test(
		"F-UP-02 drop 3 files on the document list",
		{ tag: ["@functional", "@upload", "@sanity"] },
		async ({ page, api }, testInfo) => {
			test.setTimeout(120_000);
			const project = await createProject(api, `${AREA_PREFIX} drop`);
			const titles = ["up-02", "up-03", "up-04"].map((suffix) => `${AREA_PREFIX} ${suffix}`);
			const files = writePdfs(testInfo.outputPath("pdfs"), titles);

			await page.goto(`/wikify/project/${project}`);
			const emptyState = page.getByText("No documents yet");
			await expect(emptyState).toBeVisible();
			await dropFiles(page, emptyState, files);

			await expect(page.getByText("3 documents queued")).toBeVisible();
			for (const title of titles) {
				await expect(
					page.getByRole("link", { name: new RegExp(escapeRegExp(title)) }),
				).toBeVisible();
			}
			const rows = await projectImports(api, project);
			expect(rows.map((row) => row.import_title).sort()).toEqual([...titles].sort());
			for (const row of rows) expect(STARTED).toContain(row.status);
		},
	);
});
