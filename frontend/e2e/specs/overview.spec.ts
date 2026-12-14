import { PREFIX } from "../helpers/env";
import { expect, test } from "../helpers/test";
import { cloneImport, createProject, wikiPages } from "../helpers/wikify";

const NAME = `${PREFIX} overview ${Date.now()}`;
const CAMPUS = `${NAME} campus`;
const BROKEN_TABLE = "| Organ | Role |\n| Kidney | Filters blood |";

const run = { import: "", sourceDocument: "", wikiSpace: "", campus: "" };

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
			await expect(page.getByRole("heading", { name: "Categories" })).toBeVisible();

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
		"O-02 a Campus set by hand says so after a reload and adds a timeline step @functional @overview",
		{ tag: ["@functional", "@overview"] },
		async ({ page, api }) => {
			await page.goto(`/wikify/import/${run.import}/overview`);
			await page.getByRole("button", { name: /^Campus/ }).click();
			await page.getByRole("option", { name: CAMPUS }).click();
			await page.keyboard.press("Escape");
			await expect
				.poll(async () =>
					(await api.call("wikify.api.categories.get_import_values", { import_name: run.import }))
						.filters.Campus?.values,
				)
				.toEqual([run.campus]);

			await page.reload();
			await expect(page.getByText("Set on this document")).toBeVisible();
			await expect(page.getByText("Changed categories").first()).toBeVisible();
		},
	);
});
