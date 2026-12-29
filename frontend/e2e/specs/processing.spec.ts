import type { Api } from "../helpers/api";
import { PREFIX } from "../helpers/env";
import { writePdfs } from "../helpers/pdf";
import { expect, test } from "../helpers/test";
import { uploadFile } from "../helpers/upload";
import { createProject } from "../helpers/wikify";

const AREA_PREFIX = `${PREFIX} processing ${Date.now()}`;

// A record that no job works on, so the test costs nothing and nothing changes it in between.
async function insertImport(api: Api, title: string, pdf: string): Promise<string> {
	const project = await createProject(api, AREA_PREFIX);
	const doc = {
		doctype: "Wikify Import",
		import_title: title,
		project,
		pdf: await uploadFile(api, pdf),
		stage_label: "Queued",
	};
	return (await api.call("frappe.client.insert", { doc })).name;
}

test.describe("processing", () => {
	test(
		"F-PR-01 follow an import, cancel it and delete it",
		{ tag: ["@functional", "@parse"] },
		async ({ page, api }, testInfo) => {
			const title = `${AREA_PREFIX} pr-01`;
			const [pdf] = writePdfs(testInfo.outputPath("pdfs"), [title]);
			const name = await insertImport(api, title, pdf);

			await page.goto(`/wikify/import/${name}/wiki`);
			await expect(page.getByText("Waiting to start")).toBeVisible();
			await expect(page.getByText("You can leave this page.")).toBeVisible();
			await expect(page.locator("[aria-current=step]")).toHaveCount(0);

			const running = { started_at: "2026-01-01 10:00:00", stage_progress: 57.5 };
			await api.setValue("Wikify Import", name, {
				...running,
				stage_label: "Improving page 1/2",
				stage_key: "improve",
			});
			await page.reload();
			await expect(page.getByText("57%")).toBeVisible();
			await expect(page.locator("[aria-current=step]")).toContainText("Improve the pages");
			await expect(page.locator("[aria-current=step]")).toContainText("Improving page 1/2");

			await api.setValue("Wikify Import", name, {
				stage_label: "A label of a later version",
				stage_key: "translate",
			});
			await page.reload();
			await expect(page.getByText("A label of a later version")).toBeVisible();
			await expect(page.locator("[aria-current=step]")).toHaveCount(0);
			await expect(page.getByText("57%")).toBeHidden();

			await page.getByRole("button", { name: "Cancel import" }).click();
			const question = page.getByRole("dialog", { name: "Cancel this import?" });
			await question.getByRole("button", { name: "Keep importing" }).click();
			await expect(question).toBeHidden();
			await page.getByRole("button", { name: "Cancel import" }).click();
			await question.getByRole("button", { name: "Cancel import" }).click();

			await expect(page.getByText("The import was cancelled")).toBeVisible();
			await expect(page.getByText(/No page is finished yet/)).toBeVisible();
			await expect(page.getByRole("button", { name: "Continue" }).first()).toBeEnabled();
			expect(await api.getValue("Wikify Import", name, "status")).toBe("Failed");

			await page.getByRole("button", { name: "More actions" }).click();
			await page.getByRole("menuitem", { name: "Delete document" }).click();
			await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
			await expect(page).toHaveURL(/\/wikify\/project\//);
		},
	);
});
