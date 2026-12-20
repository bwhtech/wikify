import type { Api, Row } from "../helpers/api";
import { PREFIX } from "../helpers/env";
import { expect, test } from "../helpers/test";
import { cloneImport, createProject, wikiPages } from "../helpers/wikify";

const NAME = `${PREFIX} overview ${Date.now()}`;
const CAMPUS = `${NAME} campus`;
const BROKEN_TABLE = "| Organ | Role |\n| Kidney | Filters blood |";

const run = { import: "", sourceDocument: "", wikiSpace: "", campus: "" };

async function valuesOf(api: Api, filter: string): Promise<string[]> {
	const { categories } = await api.getDoc("Wikify Import", run.import);
	return categories.filter((row: Row) => row.filter === filter).map((row: Row) => row.category);
}

test.describe("1.0 Overview tab", () => {
	test.beforeAll(async ({ api, fixture }) => {
		test.setTimeout(300_000);
		const project = await createProject(api, NAME);
		const clone = await cloneImport(api, fixture.source.import, { title: NAME, project });
		Object.assign(run, clone);
		run.campus = (
			await api.call("frappe.client.insert", {
				doc: { doctype: "Wikify Category", filter: "Campus", label: CAMPUS },
			})
		).name;
	});

	test(
		"O-01 an import opens on Overview, old tab links redirect, a spot link opens Pages @functional @overview",
		{ tag: ["@functional", "@overview", "@sanity"] },
		async ({ page, api }) => {
			await page.goto(`/wikify/import/${run.import}`);
			await expect(page.getByRole("tab", { name: "Overview", selected: true })).toBeVisible();
			await expect(page.getByRole("heading", { name: "Details" })).toBeVisible();

			await page.goto(`/wikify/import/${run.import}/activity`);
			await expect(page).toHaveURL(new RegExp(`/wikify/import/${run.import}/overview$`));

			const target = (await wikiPages(api, run.wikiSpace)).find(
				(row) =>
					!row.is_group &&
					!["Contents", "Overview"].includes(row.title) &&
					(row.content || "").length > 200,
			)!;
			await api.setValue("Wiki Document", target.name, {
				content: `${target.content}\n\n${BROKEN_TABLE}`,
			});
			const [section] = await api.getList("Source Section", {
				filters: { source_document: run.sourceDocument, wiki_document: target.name },
			});
			const spot = `section_lint:${section.name}`;
			await page.goto(`/wikify/import/${run.import}/overview?spot=${spot}`);
			await expect(page).toHaveURL(new RegExp(`/wikify/import/${run.import}/wiki\\?spot=`));
			await expect(page.getByRole("tab", { name: "Pages", selected: true })).toBeVisible();
			await expect(page.getByRole("group", { name: "Selected spot" })).toBeVisible();
		},
	);

	test(
		"O-02 a Campus set on the Overview stays after a reload @functional @overview",
		{ tag: ["@functional", "@overview"] },
		async ({ page, api }) => {
			await page.goto(`/wikify/import/${run.import}/overview`);
			await page.getByRole("button", { name: /^Campus/ }).click();
			await page.getByRole("option", { name: CAMPUS }).click();
			await page.keyboard.press("Escape");
			await expect
				.poll(() => valuesOf(api, "Campus"))
				.toEqual([run.campus]);

			await page.reload();
			await expect(page.getByRole("button", { name: /^Campus/ })).toContainText(CAMPUS);
		},
	);

	test(
		"O-03 an admin adds a value from the Overview and it is set on the document @functional @overview",
		{ tag: ["@functional", "@overview"] },
		async ({ page, api }) => {
			const label = `${NAME} type`;
			const field = page.getByRole("button", { name: /^Document type/ });
			const prompt = page.getByRole("dialog", { name: "New document type" });
			const addValue = async (value: string) => {
				await field.click();
				await page.getByRole("button", { name: "Add document type" }).click();
				await prompt.getByLabel("Name").fill(value);
				await prompt.getByRole("button", { name: "Add", exact: true }).click();
			};
			const values = () =>
				api.getList("Wikify Category", { filters: { label: ["like", label] } });

			await page.goto(`/wikify/import/${run.import}/overview`);
			await addValue(label);
			await expect(prompt).toBeHidden();
			await expect(field).toContainText(label);
			const [created] = await values();
			await expect
				.poll(() => valuesOf(api, "Document type"))
				.toEqual([created.name]);

			await page.reload();
			await expect(field).toContainText(label);

			await field.click();
			await expect(page.getByRole("option").first()).toHaveText(label);
			await page.keyboard.press("Enter");
			await expect(page.getByRole("option")).toHaveCount(0);
			await expect(field).toContainText(label);

			await addValue(label.toUpperCase());
			await expect(prompt).toContainText("already has the value");
			await prompt.getByRole("button", { name: "Cancel" }).click();
			expect(await values()).toHaveLength(1);

			await api.call("wikify.api.categories.remove", { category: created.name });
		},
	);

	test(
		"O-04 a project keeps the Campus picked when it is created @functional @overview",
		{ tag: ["@functional", "@overview"] },
		async ({ page }) => {
			await page.goto("/wikify/projects");
			await page.getByRole("button", { name: "New Project" }).click();
			const dialog = page.getByRole("dialog", { name: "New Project" });
			await dialog.getByLabel("Project name").fill(`${NAME} with a campus`);
			await dialog.getByRole("button", { name: /^Campus/ }).click();
			await page.getByRole("option", { name: CAMPUS }).click();
			await page.keyboard.press("Escape");
			await dialog.getByRole("button", { name: "Create" }).click();
			await expect(page).toHaveURL(/\/wikify\/project/);

			await page.getByRole("button", { name: "Project settings" }).click();
			const settings = page.getByRole("dialog", { name: "Project settings" });
			await expect(settings.getByRole("button", { name: /^Campus/ })).toContainText(CAMPUS);
		},
	);
});
